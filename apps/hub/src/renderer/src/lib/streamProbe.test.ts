import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiProbe } from '@/api/client'
import { clearProbeCache, prefetchProbe, probeStream, PROBE_CACHE_TTL_MS, PROBE_RENDERER_TIMEOUT_MS } from './streamProbe'

vi.mock('@/api/client', () => ({ apiProbe: vi.fn(), isServerStream: (url: string) => url.includes('/api/addons/torrent/') }))

describe('streamProbe', () => {
  beforeEach(() => {
    clearProbeCache()
    vi.mocked(apiProbe).mockReset()
    window.electron = undefined
  })

  afterEach(() => {
    vi.useRealTimers()
    window.electron = undefined
  })

  it('stream do próprio servidor não é sondado (ADD-08)', async () => {
    await expect(probeStream('http://backend.test/api/addons/torrent/bilhete/filme.mp4')).resolves.toEqual({ ok: true })
    expect(apiProbe).not.toHaveBeenCalled()
  })

  it('reaproveita probe bom e deduplica pedidos simultâneos', async () => {
    vi.mocked(apiProbe).mockResolvedValue({ ok: true, status: 200 })
    const [first, second] = await Promise.all([
      probeStream('https://a.test/live.m3u8'),
      probeStream('https://a.test/live.m3u8'),
    ])
    await probeStream('https://a.test/live.m3u8')
    expect(first).toEqual({ ok: true, status: 200 })
    expect(second).toBe(first)
    expect(apiProbe).toHaveBeenCalledTimes(1)
  })

  it('não guarda falhas e respeita fresh e TTL', async () => {
    vi.useFakeTimers()
    vi.mocked(apiProbe)
      .mockResolvedValueOnce({ ok: false, error: 'offline' })
      .mockResolvedValue({ ok: true })
    expect((await probeStream('https://b.test/x.ts')).ok).toBe(false)
    expect((await probeStream('https://b.test/x.ts')).ok).toBe(true)
    await probeStream('https://b.test/x.ts', undefined, { fresh: true })
    expect(apiProbe).toHaveBeenCalledTimes(3)
    vi.advanceTimersByTime(PROBE_CACHE_TTL_MS + 1)
    await probeStream('https://b.test/x.ts')
    expect(apiProbe).toHaveBeenCalledTimes(4)
  })

  it('usa o probe do Electron com headers e converte exceções', async () => {
    const streamProbe = vi.fn()
      .mockResolvedValueOnce({ ok: true })
      .mockRejectedValueOnce(new Error('ipc caiu'))
      .mockRejectedValueOnce('texto')
      .mockImplementationOnce(() => { throw new Error('síncrono') })
    window.electron = { streamProbe } as unknown as Window['electron']
    await probeStream('https://c.test/a.m3u8', { Referer: 'https://r.test' })
    expect(streamProbe).toHaveBeenCalledWith('https://c.test/a.m3u8', { Referer: 'https://r.test' })
    expect(await probeStream('https://c.test/b.m3u8')).toEqual({ ok: false, error: 'ipc caiu' })
    expect(await probeStream('https://c.test/c.m3u8')).toEqual({ ok: false, error: 'texto' })
    expect(streamProbe).toHaveBeenLastCalledWith('https://c.test/c.m3u8')
    expect(await probeStream('https://c.test/d.m3u8')).toEqual({ ok: false, error: 'síncrono' })
  })

  it('sonda que nunca responde vira timeout e não fica no cache (HUB-03)', async () => {
    vi.useFakeTimers()
    // A IPC do Electron pendurada (origem que manda os headers e para) prendia
    // o player em "Validando origem" e, pelo cache, também a próxima abertura.
    const streamProbe = vi.fn()
      .mockReturnValueOnce(new Promise(() => {}))
      .mockResolvedValueOnce({ ok: true, status: 200 })
    window.electron = { streamProbe } as unknown as Window['electron']
    const pending = probeStream('https://h.test/live.ts')
    await vi.advanceTimersByTimeAsync(PROBE_RENDERER_TIMEOUT_MS)
    expect(await pending).toEqual({
      ok: false,
      error: 'Timeout — a sonda da origem não respondeu',
      errorCode: 'timeout',
    })
    expect(await probeStream('https://h.test/live.ts')).toEqual({ ok: true, status: 200 })
    expect(streamProbe).toHaveBeenCalledTimes(2)
  })

  it('prefetch ignora URLs vazias e RTMP e limita o cache', async () => {
    vi.mocked(apiProbe).mockResolvedValue({ ok: true })
    prefetchProbe({ url: '  ' })
    prefetchProbe({ url: 'rtmp://x.test/live' })
    expect(apiProbe).not.toHaveBeenCalled()
    for (let i = 0; i < 70; i += 1) prefetchProbe({ url: `https://d.test/${i}.m3u8` })
    await probeStream('https://d.test/0.m3u8')
    expect(apiProbe).toHaveBeenCalledTimes(71)
  })
})
