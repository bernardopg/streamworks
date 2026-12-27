import { describe, expect, it } from 'vitest'
import { WatchMeter } from './watchMeter'

function meterAt() {
  const clock = { now: 1000 }
  return { clock, meter: new WatchMeter(() => clock.now) }
}

describe('WatchMeter (PIPE-08)', () => {
  it('separa tempo assistido, travado e parado pelo usuário', () => {
    const { clock, meter } = meterAt()
    meter.start()
    clock.now += 10_000
    meter.set('stalled')
    clock.now += 2_000.4
    meter.set('stalled') // a mesma travada, relatada de novo
    clock.now += 1_000
    meter.set('playing')
    clock.now += 5_000
    meter.set('idle')
    clock.now += 60_000
    meter.set('playing')
    clock.now += 1_000
    expect(meter.finish()).toEqual({ watchedMs: 16_000, stalledMs: 3_000, stalls: 1, switches: 0 })
  })

  it('antes do primeiro quadro só a troca de fonte conta', () => {
    const { clock, meter } = meterAt()
    meter.set('stalled')
    meter.switched()
    clock.now += 9_000
    expect(meter.finish()).toBeNull()
    meter.start()
    clock.now += 500
    meter.start() // o player avisa "pronto" a cada reconexão
    clock.now += 500
    expect(meter.finish()).toEqual({ watchedMs: 1_000, stalledMs: 0, stalls: 0, switches: 1 })
  })

  it('conta uma travada por queda, mesmo com pausa no meio', () => {
    const { clock, meter } = meterAt()
    meter.start()
    for (const state of ['stalled', 'idle', 'stalled', 'playing', 'stalled'] as const) {
      clock.now += 1_000
      meter.set(state)
    }
    clock.now += 1_000
    expect(meter.finish()).toEqual({ watchedMs: 2_000, stalledMs: 3_000, stalls: 2, switches: 0 })
  })

  it('termina uma vez só', () => {
    const { meter } = meterAt()
    meter.start()
    expect(meter.finish()).not.toBeNull()
    meter.set('stalled')
    expect(meter.finish()).toBeNull()
  })

  it('relógio que volta não vira tempo negativo', () => {
    const { clock, meter } = meterAt()
    meter.start()
    clock.now -= 5_000
    expect(meter.finish()?.watchedMs).toBe(0)
  })

  it('usa o relógio da página por padrão', () => {
    const meter = new WatchMeter()
    meter.start()
    expect(meter.finish()?.watchedMs).toBeGreaterThanOrEqual(0)
  })
})
