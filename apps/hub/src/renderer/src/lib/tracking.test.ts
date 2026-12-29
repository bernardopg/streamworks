import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchTracking, sendScrobble } from '@/api/client'
import type { TrackingService } from '@/api/client'
import type { Channel } from '@/types'
import { activeServices, createScrobbler, forgetServices, SCROBBLE_SETTLE_MS } from './tracking'

vi.mock('@/api/client', () => ({ fetchTracking: vi.fn(), sendScrobble: vi.fn() }))

const service = (extra: Partial<TrackingService> = {}): TrackingService => ({
  id: 'trakt', name: 'Trakt', configured: true, keys: [], connected: true, enabled: true, needs_login: false, pending: 0, error: '', ...extra,
})
const title = (id: string): Channel => ({
  id, title: 'Lua', url: 'https://p.example.test/senha/1.mp4', logo: '', group: 'Cinema', source: '', quality: 'HD', tvg_id: id, catalog: { kind: 'movie' },
})
const actions = () => vi.mocked(sendScrobble).mock.calls.map(([event]) => event.action)
const settle = () => vi.advanceTimersByTimeAsync(SCROBBLE_SETTLE_MS)

beforeEach(() => {
  vi.useFakeTimers()
  forgetServices()
  vi.mocked(fetchTracking).mockReset().mockResolvedValue({ ok: true, services: [service()] })
  vi.mocked(sendScrobble).mockReset().mockResolvedValue({ ok: true, accepted: 1 })
})
afterEach(() => vi.useRealTimers())

describe('activeServices', () => {
  it('guarda a resposta por alguns minutos e esquece quando a conta muda', async () => {
    vi.mocked(fetchTracking).mockResolvedValue({ ok: true, services: [service(), service({ id: 'simkl', enabled: false })] })
    expect((await activeServices(0)).map(item => item.id)).toEqual(['trakt'])
    await activeServices(1000)
    expect(fetchTracking).toHaveBeenCalledTimes(1)
    await activeServices(10 * 60_000)
    forgetServices()
    await activeServices(10 * 60_000)
    expect(fetchTracking).toHaveBeenCalledTimes(3)
  })

  it('servidor antigo não tem a rota: nenhuma conta', async () => {
    vi.mocked(fetchTracking).mockRejectedValue(new Error('HTTP 404'))
    expect(await activeServices()).toEqual([])
  })
})

describe('createScrobbler', () => {
  it('manda início, pausa e fim, sem URL, e junta as trocas rápidas', async () => {
    let position = 10
    const scrobbler = createScrobbler(title('vod_a'), () => ({ position, duration: 100 }))
    scrobbler.notify('start')
    await settle()
    scrobbler.notify('pause')
    scrobbler.notify('start')
    await settle()
    expect(actions()).toEqual(['start'])
    scrobbler.notify('pause')
    await settle()
    position = 95
    scrobbler.close()
    scrobbler.close()
    expect(actions()).toEqual(['start', 'pause', 'stop'])
    const [event, closing] = vi.mocked(sendScrobble).mock.calls[2]
    expect(event).toMatchObject({ key: 'vod_a', progress: { position: 95, duration: 100, kind: 'movie' } })
    expect(closing).toBe(true)
    expect(JSON.stringify(event)).not.toContain('senha')
  })

  it('reabrir o título continua a mesma reprodução; outro título é outra', async () => {
    const watch = async (id: string) => {
      const scrobbler = createScrobbler(title(id), () => ({ position: 50, duration: 100 }))
      scrobbler.notify('start')
      await settle()
      scrobbler.close()
      return vi.mocked(sendScrobble).mock.calls.at(-1)![0].session
    }
    const first = await watch('vod_b')
    expect(first).toMatch(/^[0-9a-f]{24}$/)
    expect(await watch('vod_b')).toBe(first)
    expect(await watch('vod_c')).not.toBe(first)
  })

  it('usa o último ponto bom quando o vídeo já foi zerado e ignora falha do servidor', async () => {
    vi.mocked(sendScrobble).mockRejectedValue(new Error('HTTP 500'))
    let point: { position: number; duration: number } | null = { position: 30, duration: 100 }
    const scrobbler = createScrobbler(title('vod_d'), () => point)
    scrobbler.notify('start')
    await settle()
    point = null
    scrobbler.close()
    expect(vi.mocked(sendScrobble).mock.calls[1][0].progress.position).toBe(30)
  })

  it('sem conta ligada, ou sem o vídeo ter começado, nada sai', async () => {
    createScrobbler(title('vod_e'), () => ({ position: 1, duration: 9 })).close()
    vi.mocked(fetchTracking).mockResolvedValue({ ok: true, services: [service({ connected: false })] })
    forgetServices()
    const scrobbler = createScrobbler(title('vod_e'), () => ({ position: 1, duration: 9 }))
    scrobbler.notify('start')
    await settle()
    scrobbler.close()
    expect(sendScrobble).not.toHaveBeenCalled()
  })
})
