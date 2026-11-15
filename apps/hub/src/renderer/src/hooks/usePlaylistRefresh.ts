import { useState, useEffect, useCallback, useRef } from 'react'
import { cancelJob, fetchPlaylistStatus, fetchValidateStatus, startValidate } from '@/api/client'
import type { PlaylistStatusResponse, ValidateStatusResponse } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'

export interface PlaylistRefreshState {
  status: PlaylistStatusResponse | null
  validateStatus: ValidateStatusResponse | null
  isRefreshing: boolean
  startRefresh: (preset?: string) => Promise<void>
  cancelRefresh: () => void
}

export function usePlaylistRefresh(onComplete?: () => void): PlaylistRefreshState {
  const [status, setStatus] = useState<PlaylistStatusResponse | null>(null)
  const [validateStatus, setValidateStatus] = useState<ValidateStatusResponse | null>(null)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const pollFailuresRef = useRef(0)
  const activeJobIdRef = useRef<string | null>(null)

  const stopPoll = useCallback(() => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null }
  }, [])

  const fetchStatus = useCallback(async () => {
    try {
      const s = await fetchPlaylistStatus()
      if (s.ok) setStatus(s)
    } catch { /* backend not ready yet */ }
  }, [])

  const beginPolling = useCallback((expectedJobId?: string) => {
    stopPoll()
    activeJobIdRef.current = expectedJobId ?? null
    pollFailuresRef.current = 0
    pollRef.current = setInterval(async () => {
      try {
        const vs = await fetchValidateStatus()
        pollFailuresRef.current = 0
        if (expectedJobId && vs.job_id !== expectedJobId) {
          stopPoll()
          activeJobIdRef.current = null
          setIsRefreshing(false)
          setValidateStatus({
            ok: false,
            running: false,
            log: ['[error] O backend iniciou outra operação antes deste status ser coletado'],
            exitcode: -1,
          })
          return
        }
        setValidateStatus(vs)
        if (!vs.running) {
          stopPoll()
          activeJobIdRef.current = null
          setIsRefreshing(false)
          void fetchStatus()
          if (vs.exitcode === 0) onComplete?.()
        }
      } catch (err) {
        pollFailuresRef.current += 1
        if (pollFailuresRef.current < 3) return
        stopPoll()
        activeJobIdRef.current = null
        setIsRefreshing(false)
        setValidateStatus({
          ok: false,
          running: false,
          log: [`[error] Falha ao acompanhar o backend: ${err instanceof Error ? err.message : String(err)}`],
          exitcode: -1,
        })
      }
    }, 1500)
  }, [fetchStatus, onComplete, stopPoll])

  useEffect(() => {
    const cancel = deferEffect(fetchStatus)
    void fetchValidateStatus()
      .then(vs => {
        if (vs.kind === 'pipeline') return
        setValidateStatus(vs)
        if (vs.running && vs.kind !== 'pipeline') {
          setIsRefreshing(true)
          beginPolling(vs.job_id)
        }
      })
      .catch(() => {})
    const t = setInterval(() => void fetchStatus(), 30_000)
    return () => {
      cancel()
      clearInterval(t)
    }
  }, [beginPolling, fetchStatus])

  const startRefresh = useCallback(async (preset = 'fast') => {
    if (isRefreshing) return
    try {
      const res = await startValidate(preset)
      if (!res.ok) {
        setValidateStatus({
          ok: false,
          running: false,
          preset,
          log: [`[error] ${res.message ?? 'O backend recusou a validação'}`],
          exitcode: -1,
        })
        return
      }
      setValidateStatus({
        ok: true,
        running: true,
        preset,
        job_id: res.job_id,
        log: ['[info] validação iniciada'],
      })
      setIsRefreshing(true)
      beginPolling(res.job_id)
    } catch (err) {
      setValidateStatus({
        ok: false,
        running: false,
        preset,
        log: [`[error] ${err instanceof Error ? err.message : String(err)}`],
        exitcode: -1,
      })
    }
  }, [beginPolling, isRefreshing])

  const cancelRefresh = useCallback(() => {
    if (!isRefreshing) return
    const jobId = activeJobIdRef.current
    if (!jobId) {
      setValidateStatus((prev) => prev && ({
        ...prev,
        log: [...prev.log, '[error] Identificador da operação indisponível; atualize o status'],
      }))
      return
    }
    void cancelJob(jobId).catch((err) => {
      setValidateStatus((prev) => prev && ({
        ...prev,
        log: [
          ...prev.log,
          `[error] ${err instanceof Error ? err.message : String(err)}`,
        ],
      }))
    })
    // Keep polling so UI reflects the actual process exit.
    setValidateStatus((prev) => {
      if (!prev) return prev
      const last = prev.log[prev.log.length - 1] || ''
      if (last.includes('cancel solicitado')) return prev
      return { ...prev, log: [...prev.log, '[info] cancel solicitado'] }
    })
  }, [isRefreshing])

  useEffect(() => () => stopPoll(), [stopPoll])

  return { status, validateStatus, isRefreshing, startRefresh, cancelRefresh }
}
