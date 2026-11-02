import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchPreferences, savePreferences } from '@/api/client'
import type { Channel } from '@/types'
import { channelToGroup } from '@/lib/groups'
import { LIBRARY_KEY } from '@/lib/library'
import { LIBRARY_SYNC_DEBOUNCE_MS, useLibrary } from './useLibrary'

vi.mock('@/api/client', () => ({
  fetchPreferences: vi.fn(),
  savePreferences: vi.fn(),
}))

function channel(id: string): Channel {
  return { id, title: `Canal ${id}`, url: `http://x/${id}`, logo: '', group: 'G', source: 's', quality: 'HD', tvg_id: id }
}

const emptyDocument = { updated_at: 0, favorites: [], history: [], vod_progress: {} }

beforeEach(() => {
  localStorage.clear()
  vi.mocked(fetchPreferences).mockReset()
  vi.mocked(savePreferences).mockReset()
})

afterEach(() => vi.useRealTimers())

describe('useLibrary', () => {
  it('funciona só local sem sincronização e persiste no localStorage', () => {
    const { result } = renderHook(() => useLibrary(false))
    const group = channelToGroup(channel('a'))
    act(() => result.current.toggleFavorite(group))
    expect(result.current.isFavorite(group)).toBe(true)
    expect(result.current.favorites.map(item => item.id)).toEqual(['a'])
    act(() => result.current.pushHistory(channel('h')))
    act(() => result.current.removeHistory('h'))
    act(() => result.current.pushHistory(channel('h2')))
    act(() => result.current.clearHistory())
    act(() => result.current.saveVodProgress(channel('m'), 300, 900))
    expect(result.current.vodProgressFor('m')?.position).toBe(300)
    expect(result.current.continueWatching).toHaveLength(1)
    let imported = 0
    act(() => { imported = result.current.importFavorites([channel('b')]) })
    expect(imported).toBe(1)
    act(() => result.current.refreshFavorites({ a: { ...group, key: 'GRUPO' } }))
    expect(result.current.favoriteEntries.map(entry => entry.key)).toEqual(['GRUPO', 'b'])
    expect(JSON.parse(localStorage.getItem(LIBRARY_KEY) ?? '{}').favorites).toHaveLength(2)
    expect(fetchPreferences).not.toHaveBeenCalled()
  })

  it('adota o documento do servidor quando ele é mais novo', async () => {
    vi.mocked(fetchPreferences).mockResolvedValue({
      ok: true,
      preferences: {
        ...emptyDocument,
        updated_at: 99,
        favorites: [{ key: 'S', channel: channel('s'), addedAt: 1 }],
      },
    })
    const { result } = renderHook(() => useLibrary(true))
    await waitFor(() => expect(result.current.favoriteEntries.map(entry => entry.key)).toEqual(['S']))
    expect(savePreferences).not.toHaveBeenCalled()
  })

  it('publica mudanças locais com debounce e adota o servidor se ele venceu', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(fetchPreferences).mockResolvedValue({ ok: true, preferences: emptyDocument })
    vi.mocked(savePreferences)
      .mockResolvedValueOnce({ ok: true, saved: true, preferences: emptyDocument })
      .mockResolvedValueOnce({
        ok: true,
        saved: false,
        preferences: { ...emptyDocument, updated_at: Date.now() + 60_000, history: [channel('remoto')] },
      })
    const { result } = renderHook(() => useLibrary(true))
    await waitFor(() => expect(fetchPreferences).toHaveBeenCalled())
    act(() => result.current.pushHistory(channel('local')))
    await act(async () => { await vi.advanceTimersByTimeAsync(LIBRARY_SYNC_DEBOUNCE_MS + 10) })
    expect(savePreferences).toHaveBeenCalledTimes(1)
    expect(vi.mocked(savePreferences).mock.calls[0][0].history).toEqual([channel('local')])

    act(() => result.current.pushHistory(channel('outro')))
    await act(async () => { await vi.advanceTimersByTimeAsync(LIBRARY_SYNC_DEBOUNCE_MS + 10) })
    await waitFor(() => expect(result.current.history.map(item => item.id)).toEqual(['remoto']))
  })

  it('recarrega ao voltar a aba e para de sincronizar se o backend recusa', async () => {
    vi.mocked(fetchPreferences)
      .mockResolvedValueOnce({ ok: false, preferences: emptyDocument })
      .mockRejectedValueOnce(new Error('HTTP 401'))
    const { result, unmount } = renderHook(() => useLibrary(true))
    await waitFor(() => expect(fetchPreferences).toHaveBeenCalledTimes(1))
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' })
    document.dispatchEvent(new Event('visibilitychange'))
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
    document.dispatchEvent(new Event('visibilitychange'))
    await waitFor(() => expect(fetchPreferences).toHaveBeenCalledTimes(2))
    document.dispatchEvent(new Event('visibilitychange'))
    act(() => result.current.pushHistory(channel('x')))
    expect(fetchPreferences).toHaveBeenCalledTimes(2)
    expect(savePreferences).not.toHaveBeenCalled()
    unmount()
  })

  it('desliga a sincronização quando o envio falha', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(fetchPreferences).mockResolvedValue({ ok: true, preferences: emptyDocument })
    vi.mocked(savePreferences)
      .mockResolvedValueOnce({ ok: false, saved: false, preferences: emptyDocument })
      .mockRejectedValueOnce(new Error('offline'))
    const { result } = renderHook(() => useLibrary(true))
    await waitFor(() => expect(fetchPreferences).toHaveBeenCalled())
    act(() => result.current.pushHistory(channel('a')))
    await act(async () => { await vi.advanceTimersByTimeAsync(LIBRARY_SYNC_DEBOUNCE_MS + 10) })
    act(() => result.current.pushHistory(channel('b')))
    await act(async () => { await vi.advanceTimersByTimeAsync(LIBRARY_SYNC_DEBOUNCE_MS + 10) })
    act(() => result.current.pushHistory(channel('c')))
    await act(async () => { await vi.advanceTimersByTimeAsync(LIBRARY_SYNC_DEBOUNCE_MS + 10) })
    expect(savePreferences).toHaveBeenCalledTimes(2)
  })
})
