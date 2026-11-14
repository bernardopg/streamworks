import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { usePlaylistRefresh } from './usePlaylistRefresh'
import {
  cancelJob,
  fetchPlaylistStatus,
  fetchValidateStatus,
  startValidate,
} from '@/api/client'

vi.mock('@/api/client', () => ({
  cancelJob: vi.fn(),
  fetchPlaylistStatus: vi.fn(),
  fetchValidateStatus: vi.fn(),
  startValidate: vi.fn(),
}))

const playlistStatus = {
  ok: true,
  functional_exists: true,
  normalized_exists: true,
  mtime: 123,
  age_seconds: 5,
}

async function flushAsyncWork() {
  await act(async () => {
    await Promise.resolve()
    await Promise.resolve()
  })
}

describe('usePlaylistRefresh', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.mocked(fetchPlaylistStatus).mockResolvedValue(playlistStatus)
    vi.mocked(startValidate).mockResolvedValue({ ok: true, job_id: 'validation-1' })
    vi.mocked(fetchValidateStatus).mockResolvedValue({
      ok: true,
      running: false,
      job_id: 'validation-1',
      log: ['done'],
      exitcode: 0,
    })
    vi.mocked(cancelJob).mockResolvedValue({ ok: true })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.resetAllMocks()
  })

  it('busca status inicial e conclui o polling da validação', async () => {
    const onComplete = vi.fn()
    const { result } = renderHook(() => usePlaylistRefresh(onComplete))

    await flushAsyncWork()
    expect(result.current.status).toEqual(playlistStatus)

    await act(async () => {
      await result.current.startRefresh('deep')
    })
    expect(startValidate).toHaveBeenCalledWith('deep')
    expect(result.current.isRefreshing).toBe(true)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500)
    })

    expect(result.current.isRefreshing).toBe(false)
    expect(result.current.validateStatus?.running).toBe(false)
    expect(onComplete).toHaveBeenCalledTimes(1)
  })

  it('não inicia outro job enquanto uma validação já está rodando', async () => {
    const { result } = renderHook(() => usePlaylistRefresh())
    await flushAsyncWork()

    await act(async () => {
      await result.current.startRefresh()
    })
    expect(result.current.isRefreshing).toBe(true)

    await act(async () => {
      await result.current.startRefresh()
    })

    expect(startValidate).toHaveBeenCalledTimes(1)
  })

  it('cancela somente o job de validação exibido', async () => {
    const { result } = renderHook(() => usePlaylistRefresh())
    await flushAsyncWork()

    await act(async () => {
      await result.current.startRefresh('fast')
    })
    act(() => result.current.cancelRefresh())

    expect(cancelJob).toHaveBeenCalledWith('validation-1')
  })

  it('detecta job trocado, falhas repetidas e recusa do backend', async () => {
    const { result } = renderHook(() => usePlaylistRefresh())
    await flushAsyncWork()

    vi.mocked(fetchValidateStatus).mockResolvedValue({ ok: true, running: true, job_id: 'outro', log: [] })
    await act(async () => { await result.current.startRefresh() })
    await act(async () => { await vi.advanceTimersByTimeAsync(1500) })
    expect(result.current.isRefreshing).toBe(false)
    expect(result.current.validateStatus?.log[0]).toMatch(/outra operação/)

    vi.mocked(fetchValidateStatus).mockRejectedValue(new Error('offline'))
    await act(async () => { await result.current.startRefresh() })
    await act(async () => { await vi.advanceTimersByTimeAsync(1500 * 3) })
    expect(result.current.isRefreshing).toBe(false)
    expect(result.current.validateStatus?.log[0]).toMatch(/Falha ao acompanhar o backend: offline/)

    vi.mocked(startValidate).mockResolvedValueOnce({ ok: false, message: 'ocupado' })
    await act(async () => { await result.current.startRefresh() })
    expect(result.current.validateStatus?.log[0]).toBe('[error] ocupado')
    vi.mocked(startValidate).mockResolvedValueOnce({ ok: false })
    await act(async () => { await result.current.startRefresh() })
    expect(result.current.validateStatus?.log[0]).toMatch(/recusou/)
    vi.mocked(startValidate).mockRejectedValueOnce(new Error('rede'))
    await act(async () => { await result.current.startRefresh() })
    expect(result.current.validateStatus?.log[0]).toBe('[error] rede')
  })

  it('cancelamento sem job e falha do cancelamento ficam no log; status inicial falho é ignorado', async () => {
    vi.mocked(fetchPlaylistStatus).mockRejectedValue(new Error('subindo'))
    vi.mocked(fetchValidateStatus).mockResolvedValue({ ok: true, running: true, kind: 'validate', log: ['[info] x'] })
    const { result } = renderHook(() => usePlaylistRefresh())
    await flushAsyncWork()
    expect(result.current.status).toBeNull()
    // Job em andamento herdado sem id: cancelar pede atualização.
    expect(result.current.isRefreshing).toBe(true)
    act(() => result.current.cancelRefresh())
    expect(result.current.validateStatus?.log.at(-1)).toMatch(/Identificador da operação indisponível/)

    vi.mocked(fetchValidateStatus).mockResolvedValue({ ok: true, running: true, job_id: 'j1', log: ['[info] y'] })
    vi.mocked(startValidate).mockResolvedValue({ ok: true, job_id: 'j1' })
    const second = renderHook(() => usePlaylistRefresh())
    await flushAsyncWork()
    vi.mocked(cancelJob).mockRejectedValueOnce(new Error('negado'))
    act(() => second.result.current.cancelRefresh())
    await flushAsyncWork()
    expect(second.result.current.validateStatus?.log.join(' ')).toMatch(/negado/)
  })

  it('ignora status de pipeline no boot e atualiza a cada 30 s', async () => {
    vi.mocked(fetchValidateStatus).mockResolvedValue({ ok: true, running: true, kind: 'pipeline', log: [] })
    const { result, unmount } = renderHook(() => usePlaylistRefresh())
    await flushAsyncWork()
    expect(result.current.validateStatus).toBeNull()
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(fetchPlaylistStatus).toHaveBeenCalledTimes(2)
    unmount()
  })
})
