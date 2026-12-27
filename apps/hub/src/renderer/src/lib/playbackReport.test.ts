import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { sendPlaybackEvents } from '@/api/client'
import {
  FLUSH_DELAY_MS,
  MAX_BATCH,
  MAX_PENDING,
  beforePageHide,
  errorClass,
  flushPlaybackEvents,
  installPlaybackReportFlush,
  pendingPlaybackEvents,
  reportPlayback,
  resetPlaybackReportForTests,
} from './playbackReport'

vi.mock('@/api/client', () => ({
  isElectron: () => Boolean((window as unknown as { electron?: unknown }).electron),
  sendPlaybackEvents: vi.fn(),
}))

const send = vi.mocked(sendPlaybackEvents)

beforeEach(() => {
  localStorage.clear()
  resetPlaybackReportForTests()
  send.mockReset()
  send.mockResolvedValue(200)
})

afterEach(() => {
  vi.useRealTimers()
  delete (window as unknown as { electron?: unknown }).electron
})

describe('playbackReport (AUD-19)', () => {
  it('guarda o evento sem URL nem título e manda depois de alguns segundos', async () => {
    vi.useFakeTimers()
    reportPlayback({ kind: 'vod', outcome: 'started', startupMs: 1234.6 })
    reportPlayback({ kind: 'live', outcome: 'failed', error: 'HTTP 403!' })
    const pending = pendingPlaybackEvents()
    expect(pending).toHaveLength(2)
    expect(pending[0]).toEqual({
      id: expect.stringMatching(/^h[0-9a-f]{24}$/),
      kind: 'vod',
      outcome: 'started',
      client: 'pwa',
      startup_ms: 1235,
    })
    expect(pending[1]).toMatchObject({ outcome: 'failed', error: 'http_403_' })
    expect(send).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(FLUSH_DELAY_MS)
    expect(send).toHaveBeenCalledExactlyOnceWith(pending, false)
    expect(pendingPlaybackEvents()).toEqual([])
  })

  it('a sessão terminada leva só números', () => {
    reportPlayback({ kind: 'live', outcome: 'ended', watch: { watchedMs: 60000, stalledMs: 1500, stalls: 2, switches: 1 } })
    expect(pendingPlaybackEvents()[0]).toEqual({
      id: expect.any(String),
      kind: 'live',
      outcome: 'ended',
      client: 'pwa',
      watched_ms: 60000,
      stalled_ms: 1500,
      stalls: 2,
      switches: 1,
    })
  })

  it('no Electron o cliente é o hub', () => {
    ;(window as unknown as { electron?: unknown }).electron = {}
    reportPlayback({ kind: 'live', outcome: 'started', startupMs: -5 })
    expect(pendingPlaybackEvents()[0]).toMatchObject({ client: 'hub', startup_ms: 0 })
  })

  it.each([0, 401, 503])('sem entrega (%i) o lote fica para a próxima vez', async status => {
    send.mockResolvedValue(status)
    reportPlayback({ kind: 'live', outcome: 'started', startupMs: 10 })
    await flushPlaybackEvents()
    expect(pendingPlaybackEvents()).toHaveLength(1)
  })

  it.each([400, 413])('lote recusado (%i) sai da fila para não repetir para sempre', async status => {
    send.mockResolvedValue(status)
    reportPlayback({ kind: 'live', outcome: 'started', startupMs: 10 })
    await flushPlaybackEvents()
    expect(pendingPlaybackEvents()).toEqual([])
  })

  it('manda no máximo um lote por pedido e preserva o que chegou durante o envio', async () => {
    const many = Array.from({ length: MAX_BATCH + 3 }, (_, i) => ({
      id: `h${String(i).padStart(24, '0')}`,
      kind: 'live',
      outcome: 'started',
      client: 'pwa',
      startup_ms: i,
    }))
    localStorage.setItem('streamworks.playback-events', JSON.stringify(many))
    send.mockImplementation(async () => {
      reportPlayback({ kind: 'vod', outcome: 'started', startupMs: 1 })
      return 200
    })
    await flushPlaybackEvents()
    expect(send.mock.calls[0][0]).toHaveLength(MAX_BATCH)
    const left = pendingPlaybackEvents()
    expect(left).toHaveLength(4)
    expect(left.at(-1)).toMatchObject({ kind: 'vod' })
  })

  it('um envio por vez', async () => {
    let release: (status: number) => void = () => {}
    send.mockImplementation(() => new Promise(resolve => { release = resolve }))
    reportPlayback({ kind: 'live', outcome: 'started', startupMs: 10 })
    const first = flushPlaybackEvents()
    await flushPlaybackEvents()
    release(200)
    await first
    expect(send).toHaveBeenCalledTimes(1)
  })

  it('fila vazia não chama o backend', async () => {
    await flushPlaybackEvents()
    expect(send).not.toHaveBeenCalled()
  })

  it('fila longa sem backend mantém só os mais recentes', () => {
    for (let i = 0; i < MAX_PENDING + 5; i++) {
      reportPlayback({ kind: 'live', outcome: 'started', startupMs: i })
    }
    const pending = pendingPlaybackEvents()
    expect(pending).toHaveLength(MAX_PENDING)
    expect(pending[0].startup_ms).toBe(5)
  })

  it('armazenamento ilegível ou cheio não quebra a reprodução', () => {
    localStorage.setItem('streamworks.playback-events', '{quebrado')
    expect(pendingPlaybackEvents()).toEqual([])
    localStorage.setItem('streamworks.playback-events', '{"a":1}')
    expect(pendingPlaybackEvents()).toEqual([])
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('QuotaExceededError')
    })
    expect(() => reportPlayback({ kind: 'live', outcome: 'started', startupMs: 1 })).not.toThrow()
    setItem.mockRestore()
  })

  it('ao fechar a página manda com keepalive, e o instalador manda o que ficou', async () => {
    reportPlayback({ kind: 'live', outcome: 'started', startupMs: 10 })
    const uninstall = installPlaybackReportFlush()
    await vi.waitFor(() => expect(send).toHaveBeenCalledWith(expect.any(Array), false))
    reportPlayback({ kind: 'vod', outcome: 'started', startupMs: 10 })
    window.dispatchEvent(new Event('pagehide'))
    await vi.waitFor(() => expect(send).toHaveBeenLastCalledWith(expect.any(Array), true))
    uninstall()
    send.mockClear()
    window.dispatchEvent(new Event('pagehide'))
    expect(send).not.toHaveBeenCalled()
  })

  it('quem fecha a sessão roda antes do envio, sem depender da ordem dos ouvintes', async () => {
    const uninstall = installPlaybackReportFlush()
    const close = vi.fn(() => reportPlayback({
      kind: 'live', outcome: 'ended', watch: { watchedMs: 5000, stalledMs: 0, stalls: 0, switches: 0 },
    }))
    const unregister = beforePageHide(close)
    window.dispatchEvent(new Event('pagehide'))
    await vi.waitFor(() => expect(send).toHaveBeenCalledWith([expect.objectContaining({ outcome: 'ended' })], true))
    unregister()
    window.dispatchEvent(new Event('pagehide'))
    expect(close).toHaveBeenCalledTimes(1)
    uninstall()
  })

  it('classe de erro curta, só com caracteres seguros', () => {
    expect(errorClass('Probe ECONNRESET')).toBe('probe_econnreset')
    expect(errorClass('___')).toBe('desconhecido')
    expect(errorClass('x'.repeat(60))).toHaveLength(40)
  })
})
