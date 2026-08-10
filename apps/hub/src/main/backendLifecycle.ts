import type { ChildProcess } from 'child_process'

export type ManagedChildProcess = Pick<
  ChildProcess,
  'exitCode' | 'kill' | 'once' | 'removeListener' | 'signalCode'
>

export type TerminationResult =
  | 'already-exited'
  | 'terminated'
  | 'killed'
  | 'signal-failed'
  | 'force-timeout'

export const BACKEND_EXIT_PORT_IN_USE = 98

/** Retorno/erro esperado quando outro processo já atende o backend local. */
export function isBackendPortConflict(exitCode: number | null, output = ''): boolean {
  return exitCode === BACKEND_EXIT_PORT_IN_USE
    || /address already in use|errno\s*98|eaddrinuse/i.test(output)
}

export interface TerminationOptions {
  graceMs?: number
  forceWaitMs?: number
  /**
   * Função de kill customizada (ex.: matar o grupo de processo inteiro com
   * `process.kill(-pid, signal)` quando o filho foi spawnado com
   * `detached: true`). Recebe o sinal e retorna false se o sinal não pôde ser
   * enviado (semelhante a `child.kill`).
   */
  kill?: (signal: NodeJS.Signals) => boolean
}

function unrefTimer(timer: ReturnType<typeof setTimeout>): void {
  const timerWithUnref = timer as ReturnType<typeof setTimeout> & { unref?: () => void }
  timerWithUnref.unref?.()
}

export function terminateChildProcess(
  child: ManagedChildProcess,
  options: TerminationOptions = {},
): Promise<TerminationResult> {
  if (child.exitCode !== null || child.signalCode !== null) {
    return Promise.resolve('already-exited')
  }

  const graceMs = options.graceMs ?? 3000
  const forceWaitMs = options.forceWaitMs ?? 1000
  // Default: mata só o PID do child. Callers podem injetar matança por grupo.
  const sendSignal = options.kill ?? ((signal: NodeJS.Signals) => child.kill(signal))

  return new Promise(resolve => {
    let settled = false
    let forced = false
    const timers = new Set<ReturnType<typeof setTimeout>>()

    const finish = (result: TerminationResult) => {
      if (settled) return
      settled = true
      for (const timer of timers) clearTimeout(timer)
      timers.clear()
      child.removeListener('close', onClose)
      resolve(result)
    }
    const onClose = () => finish(forced ? 'killed' : 'terminated')

    child.once('close', onClose)
    if (!sendSignal('SIGTERM')) {
      finish('signal-failed')
      return
    }

    const forceTimer = setTimeout(() => {
      timers.delete(forceTimer)
      forced = true
      if (!sendSignal('SIGKILL')) {
        finish('signal-failed')
        return
      }
      const forceWaitTimer = setTimeout(() => {
        timers.delete(forceWaitTimer)
        finish('force-timeout')
      }, forceWaitMs)
      timers.add(forceWaitTimer)
      unrefTimer(forceWaitTimer)
    }, graceMs)
    timers.add(forceTimer)
    unrefTimer(forceTimer)
  })
}

export function isCompatibleBackendState(
  state: unknown,
  requiredApiVersion: number,
  requiredCapability: string,
  requireWebApp = false,
): boolean {
  if (typeof state !== 'object' || state === null) return false
  const candidate = state as Record<string, unknown>
  if (candidate.ok !== true) return false
  if (
    typeof candidate.api_version !== 'number'
    || candidate.api_version < requiredApiVersion
    || !Array.isArray(candidate.capabilities)
    || !candidate.capabilities.includes(requiredCapability)
  ) {
    return false
  }
  return !requireWebApp || candidate.web_app === true
}
