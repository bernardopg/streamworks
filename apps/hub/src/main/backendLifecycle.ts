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

export interface TerminationOptions {
  graceMs?: number
  forceWaitMs?: number
}

function unrefTimer(timer: ReturnType<typeof setTimeout>): void {
  const nodeTimer = timer as ReturnType<typeof setTimeout> & { unref?: () => void }
  nodeTimer.unref?.()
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
    if (!child.kill('SIGTERM')) {
      finish('signal-failed')
      return
    }

    const forceTimer = setTimeout(() => {
      timers.delete(forceTimer)
      forced = true
      if (!child.kill('SIGKILL')) {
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
