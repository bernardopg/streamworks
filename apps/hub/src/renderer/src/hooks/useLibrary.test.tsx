import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchPreferences, savePreferences, saveProgress } from '@/api/client'
import type { ProgressRecord } from '@/api/client'
import type { Channel } from '@/types'
import { channelToGroup } from '@/lib/groups'
import { LIBRARY_KEY } from '@/lib/library'
import { LIBRARY_POLL_MS, LIBRARY_SYNC_DEBOUNCE_MS, PROGRESS_RETRY_MS, PROGRESS_SYNC_INTERVAL_MS, useLibrary } from './useLibrary'

vi.mock('@/api/client', () => ({
  fetchPreferences: vi.fn(),
  savePreferences: vi.fn(),
  saveProgress: vi.fn(),
}))

function channel(id: string): Channel {
  return { id, title: `Canal ${id}`, url: `http://x/${id}`, logo: '', group: 'G', source: 's', quality: 'HD', tvg_id: id }
}

const emptyDocument = { updated_at: 0, favorites: [], history: [], vod_progress: {} }

beforeEach(() => {
  localStorage.clear()
  vi.mocked(fetchPreferences).mockReset()
  vi.mocked(savePreferences).mockReset()
  vi.mocked(saveProgress).mockReset()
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

  const withProgress = (progress: Record<string, ProgressRecord> = {}) => ({ ok: true, preferences: { ...emptyDocument, progress } })
  const echo = () => vi.mocked(saveProgress).mockImplementation(async progress => ({ ok: true, progress }))
  const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

  it('grava o progresso em intervalos e na hora ao pausar, sem mexer nos favoritos', async () => {
    vi.useFakeTimers()
    vi.mocked(fetchPreferences).mockResolvedValue(withProgress())
    echo()
    const { result } = renderHook(() => useLibrary(true))
    await tick(1)
    for (let second = 0; second < 20; second += 5) {
      act(() => result.current.saveVodProgress(channel('m'), 100 + second, 900))
      await tick(4_900)
    }
    expect(saveProgress).toHaveBeenCalledTimes(1)
    await tick(PROGRESS_SYNC_INTERVAL_MS)
    expect(saveProgress).toHaveBeenCalledTimes(2)
    expect(vi.mocked(saveProgress).mock.calls[1][0].m).toMatchObject({ position: 115, duration: 900 })
    expect(JSON.stringify(vi.mocked(saveProgress).mock.calls)).not.toContain('http://x/')

    act(() => { result.current.saveVodProgress(channel('m'), 130, 900); result.current.flushVodProgress?.() })
    // O terceiro pedido sobrevive ao fechamento da página.
    expect(vi.mocked(saveProgress).mock.calls[2]).toEqual([expect.objectContaining({ m: expect.objectContaining({ position: 130 }) }), true])
    expect(JSON.parse(localStorage.getItem(LIBRARY_KEY)!).vodProgress.m.position).toBe(130)
    await tick(1)
    result.current.flushVodProgress?.()
    expect(saveProgress).toHaveBeenCalledTimes(3)
    expect(savePreferences).not.toHaveBeenCalled()
  })

  it('continua do ponto de outro aparelho mesmo com o documento mais antigo', async () => {
    vi.useFakeTimers()
    vi.mocked(fetchPreferences).mockResolvedValue(withProgress())
    vi.mocked(savePreferences).mockImplementation(async preferences => ({ ok: true, saved: true, preferences }))
    const { result } = renderHook(() => useLibrary(true))
    await tick(1)
    act(() => result.current.pushHistory(channel('h')))
    vi.mocked(fetchPreferences).mockResolvedValue(withProgress({ vod_a: { updated_at: 5, position: 321, duration: 900, kind: 'movie', title: 'Lua' } }))
    await tick(LIBRARY_POLL_MS)
    expect(result.current.vodProgressFor('vod_a')).toMatchObject({ position: 321, channel: { title: 'Lua', url: '' } })
    expect(result.current.history).toHaveLength(1)
    expect(result.current.titleProgress?.vod_a).toBeDefined()
    // O que veio do servidor não volta para ele.
    expect(saveProgress).not.toHaveBeenCalled()
  })

  it('adota o documento mais novo sem perder o que só este aparelho viu', async () => {
    localStorage.setItem(LIBRARY_KEY, JSON.stringify({ updatedAt: 1, favorites: [], history: [], vodProgress: { m: { channel: channel('m'), position: 60, duration: 900, updatedAt: 4 } } }))
    vi.mocked(fetchPreferences).mockResolvedValue({ ok: true, preferences: { ...withProgress().preferences, updated_at: 99, favorites: [{ key: 'S', channel: channel('s'), addedAt: 1 }] } })
    echo()
    const { result } = renderHook(() => useLibrary(true))
    await waitFor(() => expect(result.current.favorites).toHaveLength(1))
    expect(result.current.vodProgressFor('m')?.position).toBe(60)
    await waitFor(() => expect(saveProgress).toHaveBeenCalledTimes(1))
  })

  it('servidor fora do ar: guarda no aparelho e manda quando ele volta', async () => {
    vi.useFakeTimers()
    vi.mocked(fetchPreferences).mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValue(withProgress())
    vi.mocked(saveProgress).mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValueOnce({ ok: false })
      .mockImplementation(async () => ({ ok: true, progress: {} }))
    const { result } = renderHook(() => useLibrary(true))
    await tick(1)
    act(() => result.current.saveVodProgress(channel('m'), 100, 900))
    await tick(LIBRARY_POLL_MS)
    await tick(1)
    expect(saveProgress).toHaveBeenCalledTimes(1)
    await tick(PROGRESS_RETRY_MS)
    expect(saveProgress).toHaveBeenCalledTimes(2)
    await tick(PROGRESS_RETRY_MS)
    expect(saveProgress).toHaveBeenCalledTimes(3)
    // O servidor podou o título. Cada leitura seguinte volta sem ele, e ele não
    // pode ser reenviado: um intervalo por vez, para a tela renderizar entre eles.
    const reads = vi.mocked(fetchPreferences).mock.calls.length
    for (let minute = 0; minute < 6; minute += 1) await tick(PROGRESS_RETRY_MS)
    expect(vi.mocked(fetchPreferences).mock.calls.length).toBeGreaterThanOrEqual(reads + 6)
    expect(saveProgress).toHaveBeenCalledTimes(3)
    expect(result.current.vodProgressFor('m')?.position).toBe(100)
  })

  const stored = (extra: object) => localStorage.setItem(LIBRARY_KEY, JSON.stringify({ updatedAt: 1, favorites: [], history: [], vodProgress: {}, ...extra }))
  const favorite = (key: string) => ({ key, channel: channel(key), addedAt: 1 })
  const film = { channel: { ...channel('vod_a'), catalog: { kind: 'movie' } }, position: 60, duration: 900, updatedAt: 4 }

  it('servidor antigo: o documento segue com o progresso, e o de lá não é apagado', async () => {
    vi.useFakeTimers()
    stored({ vodProgress: { vod_a: film } })
    vi.mocked(fetchPreferences).mockResolvedValue({ ok: true, preferences: { ...emptyDocument, updated_at: 9, vod_progress: { vod_b: { ...film, channel: { ...film.channel, id: 'vod_b' } } } } })
    vi.mocked(savePreferences).mockImplementation(async preferences => ({ ok: true, saved: true, preferences }))
    const { result } = renderHook(() => useLibrary(true))
    await tick(1)
    act(() => result.current.pushHistory(channel('h')))
    await tick(LIBRARY_SYNC_DEBOUNCE_MS)
    expect(Object.keys(vi.mocked(savePreferences).mock.calls[0][0].vod_progress).sort()).toEqual(['vod_a', 'vod_b'])
    // Só o documento inteiro leva a posição nova.
    act(() => result.current.saveVodProgress(film.channel, 120, 900))
    await tick(LIBRARY_SYNC_DEBOUNCE_MS)
    expect(vi.mocked(savePreferences).mock.calls[1][0].vod_progress.vod_a).toMatchObject({ position: 120 })
    expect(saveProgress).not.toHaveBeenCalled()
  })

  it('servidor que voltou de versão no meio da sessão recebe o progresso de novo', async () => {
    vi.useFakeTimers()
    stored({ vodProgress: { vod_a: film } })
    vi.mocked(fetchPreferences).mockResolvedValue(withProgress())
    echo()
    // A resposta do servidor antigo não traz `progress`: ele acabou de gravar um mapa vazio.
    vi.mocked(savePreferences).mockImplementation(async preferences => ({ ok: true, saved: true, preferences: { ...preferences } }))
    const { result } = renderHook(() => useLibrary(true))
    await tick(1)
    act(() => result.current.pushHistory(channel('h')))
    await tick(LIBRARY_SYNC_DEBOUNCE_MS)
    await tick(LIBRARY_SYNC_DEBOUNCE_MS)
    expect(vi.mocked(savePreferences).mock.calls.map(([document]) => Object.keys(document.vod_progress))).toEqual([[], ['vod_a']])
  })

  it('aparelho atrasado que só abriu um canal não apaga os favoritos dos outros', async () => {
    vi.useFakeTimers()
    stored({ updatedAt: Date.now() + 1000, favorites: [favorite('globo')], favoritesBase: { revision: 'r1', keys: ['globo'] } })
    const server = (revision: string, keys: string[]) => ({ ok: true, revision, preferences: { ...withProgress().preferences, updated_at: 5, favorites: keys.map(favorite) } })
    vi.mocked(fetchPreferences).mockResolvedValue(server('r2', ['sbt', 'globo']))
    // Entre a leitura e o envio, outro aparelho mudou a lista outra vez.
    vi.mocked(savePreferences).mockResolvedValueOnce({ ...server('r3', ['espn', 'sbt', 'globo']), saved: false })
      .mockImplementation(async preferences => ({ ok: true, saved: true, revision: 'r4', preferences: { ...preferences, progress: {} } }))
    const { result } = renderHook(() => useLibrary(true))
    await tick(1)
    expect(result.current.favoriteEntries.map(item => item.key)).toEqual(['sbt', 'globo'])
    act(() => result.current.pushHistory(channel('h')))
    await tick(LIBRARY_SYNC_DEBOUNCE_MS)
    await tick(LIBRARY_SYNC_DEBOUNCE_MS)
    const sent = vi.mocked(savePreferences).mock.calls.map(([document, revision]) => [revision, (document.favorites as { key: string }[]).map(item => item.key)])
    expect(sent).toEqual([['r2', ['sbt', 'globo']], ['r3', ['espn', 'sbt', 'globo']]])
    expect(JSON.parse(localStorage.getItem(LIBRARY_KEY)!).favoritesBase).toEqual({ revision: 'r4', keys: ['espn', 'sbt', 'globo'] })
  })
})
