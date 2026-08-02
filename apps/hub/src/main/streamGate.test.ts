import { describe, expect, it } from 'vitest'
import { createStreamGate } from './streamGate'

/**
 * Simula o controller de um ReadableStream: depois de fechado, `enqueue` e
 * `close` lançam ERR_INVALID_STATE — é exatamente o que o Node faz e o que
 * derrubava o main process quando o ffmpeg entregava chunks pós-cancelamento.
 */
function fakeController() {
  const chunks: Uint8Array[] = []
  let state: 'open' | 'closed' = 'open'
  return {
    chunks,
    get state() { return state },
    closeExternally() { state = 'closed' },
    controller: {
      enqueue(chunk: Uint8Array) {
        if (state === 'closed') throw new TypeError('Invalid state: Controller is already closed')
        chunks.push(chunk)
      },
      close() {
        if (state === 'closed') throw new TypeError('Invalid state: Controller is already closed')
        state = 'closed'
      },
      error() {
        state = 'closed'
      },
    } as unknown as ReadableStreamDefaultController<Uint8Array>,
  }
}

describe('createStreamGate', () => {
  it('encaminha chunks enquanto o stream está aberto', () => {
    const fake = fakeController()
    const gate = createStreamGate<Uint8Array>()
    gate.attach(fake.controller)

    gate.enqueue(new Uint8Array([1]))
    gate.enqueue(new Uint8Array([2]))

    expect(fake.chunks.length).toBe(2)
    expect(gate.closed).toBe(false)
  })

  it('ignora enqueue e close depois de release() do cancel()', () => {
    const fake = fakeController()
    const gate = createStreamGate<Uint8Array>()
    gate.attach(fake.controller)

    gate.release()
    fake.closeExternally()

    expect(() => gate.enqueue(new Uint8Array([1]))).not.toThrow()
    expect(() => gate.close()).not.toThrow()
    expect(fake.chunks.length).toBe(0)
  })

  it('não propaga throw quando o controller fecha sem passar pelo gate', () => {
    const fake = fakeController()
    const gate = createStreamGate<Uint8Array>()
    gate.attach(fake.controller)
    fake.closeExternally()

    expect(() => gate.enqueue(new Uint8Array([1]))).not.toThrow()
    expect(gate.closed).toBe(true)
    expect(() => gate.close()).not.toThrow()
  })

  it('fecha uma única vez', () => {
    const fake = fakeController()
    const gate = createStreamGate<Uint8Array>()
    gate.attach(fake.controller)

    gate.close()
    expect(fake.state).toBe('closed')
    expect(() => gate.close()).not.toThrow()
  })

  it('não explode quando nada foi anexado ainda', () => {
    const gate = createStreamGate<Uint8Array>()
    expect(() => gate.enqueue(new Uint8Array([1]))).not.toThrow()
    expect(() => gate.close()).not.toThrow()
    expect(() => gate.error(new Error('x'))).not.toThrow()
  })
})
