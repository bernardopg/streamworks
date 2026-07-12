import { useState, useEffect, useCallback, useRef } from 'react'
import { cancelJob, fetchPlaylistStatus, fetchValidateStatus, startValidate } from '@/api/client'
import type { PlaylistStatusResponse, ValidateStatusResponse } from '@/api/client'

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

  const stopPoll = useCallback(() => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null }
  }, [])

  const fetchStatus = useCallback(async () => {
    try {
      const s = await fetchPlaylistStatus()
      if (s.ok) setStatus(s)
    } catch { /* backend not ready yet */ }
  }, [])

  useEffect(() => {
    void fetchStatus()
    const t = setInterval(() => void fetchStatus(), 30_000)
    return () => clearInterval(t)
  }, [fetchStatus])

  const startRefresh = useCallback(async (preset = 'fast') => {
    if (isRefreshing) return
    const res = await startValidate(preset)
    if (!res.ok) return
    setIsRefreshing(true)

    pollRef.current = setInterval(async () => {
      try {
        const vs = await fetchValidateStatus()
        setValidateStatus(vs)
        if (!vs.running) {
          stopPoll()
          setIsRefreshing(false)
          void fetchStatus()
          onComplete?.()
        }
      } catch { /* server hiccup during validate */ }
    }, 1500)
  }, [isRefreshing, stopPoll, fetchStatus, onComplete])

  const cancelRefresh = useCallback(() => {
    if (!isRefreshing) return
    void cancelJob().catch(() => {})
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
