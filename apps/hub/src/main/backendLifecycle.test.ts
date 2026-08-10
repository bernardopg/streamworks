import { EventEmitter } from 'events'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  isBackendPortConflict,
  isCompatibleBackendState,
  terminateChildProcess,
  type ManagedChildProcess,
} from './backendLifecycle'

class FakeChild extends EventEmitter {
  exitCode: number | null = null
  signalCode: NodeJS.Signals | null = null
  kill = vi.fn((_signal?: NodeJS.Signals | number) => true)
}

function managed(child: FakeChild): ManagedChildProcess {
  return child as unknown as ManagedChildProcess
}

afterEach(() => vi.useRealTimers())

describe('terminateChildProcess', () => {
  it('aguarda o encerramento gracioso após SIGTERM', async () => {
    const child = new FakeChild()
    const result = terminateChildProcess(managed(child), { graceMs: 100 })

    expect(child.kill).toHaveBeenCalledWith('SIGTERM')
    child.emit('close', 0, null)

    await expect(result).resolves.toBe('terminated')
    expect(child.kill).toHaveBeenCalledTimes(1)
  })

  it('escala para SIGKILL depois do prazo de graça', async () => {
    vi.useFakeTimers()
    const child = new FakeChild()
    const result = terminateChildProcess(managed(child), { graceMs: 100, forceWaitMs: 50 })

    await vi.advanceTimersByTimeAsync(100)
    expect(child.kill).toHaveBeenNthCalledWith(2, 'SIGKILL')
    child.emit('close', null, 'SIGKILL')

    await expect(result).resolves.toBe('killed')
  })

  it('não sinaliza processo que já saiu', async () => {
    const child = new FakeChild()
    child.exitCode = 0

    await expect(terminateChildProcess(managed(child))).resolves.toBe('already-exited')
    expect(child.kill).not.toHaveBeenCalled()
  })
})

describe('isBackendPortConflict', () => {
  it('reconhece tanto a saída EADDRINUSE quanto as mensagens do Python', () => {
    expect(isBackendPortConflict(98)).toBe(true)
    expect(isBackendPortConflict(null, '[error] porta 8472 já está em uso (Address already in use)')).toBe(true)
    expect(isBackendPortConflict(null, 'OSError: [Errno 98] Address already in use')).toBe(true)
    expect(isBackendPortConflict(1, 'falha de configuração')).toBe(false)
  })
})

describe('isCompatibleBackendState', () => {
  const state = {
    ok: true,
    api_version: 3,
    capabilities: ['scoped_job_control'],
    web_app: true,
  }

  it('exige versão, capacidade e opcionalmente o app web', () => {
    expect(isCompatibleBackendState(state, 2, 'scoped_job_control', true)).toBe(true)
    expect(isCompatibleBackendState({ ...state, api_version: 1 }, 2, 'scoped_job_control')).toBe(false)
    expect(isCompatibleBackendState({ ...state, capabilities: [] }, 2, 'scoped_job_control')).toBe(false)
    expect(isCompatibleBackendState({ ...state, web_app: false }, 2, 'scoped_job_control', true)).toBe(false)
  })

  it('rejeita respostas ausentes ou malformadas', () => {
    expect(isCompatibleBackendState(null, 2, 'scoped_job_control')).toBe(false)
    expect(isCompatibleBackendState({ ok: false }, 2, 'scoped_job_control')).toBe(false)
  })
})
