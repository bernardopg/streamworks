import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ChannelVariant } from '@/types'
import {
  LIVE_ONLY_SOURCE_MS, LIVE_RECOVERY_LIMIT_MS, LIVE_ROUND_DELAY_MS, LIVE_SOURCE_REST_MS, LIVE_STABLE_MS, LIVE_SWITCH_AFTER_MS,
  LiveSession, whenOnline,
} from './liveRecovery'

const v = (id: string, quality: string, country = 'BR') => ({ id, quality, country }) as ChannelVariant
const list = [v('4k-1', '4K'), v('4k-2', '4K'), v('hd', 'HD'), v('fhd', 'FHD'), v('pt', '4K', 'PT')]

describe('LiveSession', () => {
  it('canal que nunca abriu não entra em recuperação', () => {
    const s = new LiveSession()
    expect(s.wasOnAir).toBe(false)
    expect(s.dropped(5)).toBe(false)
    expect(s.next(list, '4k-1', 10)).toBeNull()
  })

  it('só reabre o mesmo caminho depois de vídeo estável, e desiste do que cai sem parar', () => {
    const s = new LiveSession()
    s.ready(0)
    expect(s.dropped(LIVE_STABLE_MS - 1)).toBe(false)
    let now = 200_000
    for (let i = 0; i < 6; i++) {
      s.ready(now)
      now += LIVE_STABLE_MS
      expect(s.dropped(now)).toBe(true)
    }
    s.ready(now)
    expect(s.dropped(now + LIVE_STABLE_MS)).toBe(false)
  })

  it('insiste no mesmo caminho e sai dele no prazo, maior sem outra fonte', () => {
    const s = new LiveSession()
    s.ready(0)
    const down = LIVE_STABLE_MS
    expect(s.dropped(down)).toBe(true)
    expect([0, 1, 2, 3, 4].map(() => s.retry(down, false))).toEqual([0, 500, 1500, 3000, 3000])
    // Volta que cai de novo antes de estabilizar não renova o prazo.
    s.ready(down + 5_000)
    expect(s.dropped(down + 6_000)).toBe(true)
    expect(s.retry(down + LIVE_SWITCH_AFTER_MS, false)).toBe(3000)
    expect(s.retry(down + LIVE_SWITCH_AFTER_MS, true)).toBeNull()
    expect(s.retry(down + LIVE_SWITCH_AFTER_MS, false)).toBeNull()
    // O prazo conta da imagem parada, com duas tentativas garantidas.
    s.ready(200_000)
    expect(s.dropped(220_000, 212_000)).toBe(true)
    expect([0, 1, 2].map(() => s.retry(220_000, true))).toEqual([0, 500, null])
    s.ready(400_000)
    expect(s.dropped(420_000)).toBe(true)
    expect([0, 1, 2].map(() => s.retry(420_000 + LIVE_ONLY_SOURCE_MS, false))).toEqual([0, 500, null])
  })

  it('caminho lento garante uma tentativa só, e com outra fonte', () => {
    const s = new LiveSession()
    for (const [at, alternative, expected] of [[0, true, [0, null]], [400_000, false, [0, 500]]] as const) {
      s.ready(at)
      const now = at + LIVE_STABLE_MS + LIVE_ONLY_SOURCE_MS
      s.dropped(now, at + LIVE_STABLE_MS)
      expect([0, 1].map(() => s.retry(now, alternative, true))).toEqual(expected)
    }
  })

  it('dá a volta na lista: mesma qualidade, depois a melhor da edição, depois outra edição', () => {
    const s = new LiveSession()
    s.ready(0)
    expect(s.next(list, '4k-2', 1_000)).toEqual({ id: '4k-1', delayMs: 0 })
    expect(s.next(list, '4k-1', 2_000)).toEqual({ id: 'fhd', delayMs: 0 })
    expect(s.next(list, 'fhd', 3_000)).toEqual({ id: 'hd', delayMs: 0 })
    expect(s.next(list, 'hd', 4_000)).toEqual({ id: 'pt', delayMs: 0 })
    // Todas caídas: a que caiu há mais tempo, com pausa.
    expect(s.next(list, 'pt', 5_000)).toEqual({ id: '4k-2', delayMs: LIVE_ROUND_DELAY_MS })
    expect(s.next(list, 'pt', 1_000 + LIVE_SOURCE_REST_MS)).toEqual({ id: '4k-2', delayMs: 0 })
  })

  it('fonte que só mostra um quadro e cai não renova o prazo geral', () => {
    const s = new LiveSession()
    s.ready(0)
    for (let now = 5_000; now < LIVE_RECOVERY_LIMIT_MS; now += 5_000) {
      expect(s.next(undefined, 'só', now)).not.toBeNull()
      s.ready(now + 1_000)
    }
    expect(s.next(undefined, 'só', LIVE_RECOVERY_LIMIT_MS)).toBeNull()
  })

  it('o relógio dos prazos para enquanto não há o que tentar', () => {
    vi.useFakeTimers({ now: 1_000 })
    try {
      const s = new LiveSession()
      s.hold()
      vi.advanceTimersByTime(5_000)
      s.hold()
      expect(s.now()).toBe(1_000)
      s.release()
      s.release()
      vi.advanceTimersByTime(2_000)
      expect(s.now()).toBe(3_000)
    } finally {
      vi.useRealTimers()
    }
  })

  it('canal de uma fonte insiste nela até o prazo', () => {
    const s = new LiveSession()
    s.ready(0)
    expect(s.next(undefined, 'só', 1_000)).toEqual({ id: 'só', delayMs: LIVE_ROUND_DELAY_MS })
    expect(s.next(undefined, 'só', 1_000 + LIVE_RECOVERY_LIMIT_MS)).toBeNull()
  })
})

describe('whenOnline', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

  it('com rede roda já ou depois da espera, e o cancelamento vale', () => {
    const run = vi.fn()
    whenOnline(run)
    expect(run).toHaveBeenCalledTimes(1)
    whenOnline(run, 5_000)()
    vi.advanceTimersByTime(6_000)
    expect(run).toHaveBeenCalledTimes(1)
    whenOnline(run, 5_000)
    vi.advanceTimersByTime(5_000)
    expect(run).toHaveBeenCalledTimes(2)
  })

  it('sem rede espera o evento, e não roda depois de cancelado', () => {
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    const run = vi.fn()
    whenOnline(run, 5_000)
    const cancel = whenOnline(run)
    cancel()
    vi.advanceTimersByTime(60_000)
    expect(run).not.toHaveBeenCalled()
    window.dispatchEvent(new Event('online'))
    vi.advanceTimersByTime(0)
    expect(run).toHaveBeenCalledTimes(1)
  })
})
