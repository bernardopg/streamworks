import { useEffect, type Dispatch, type RefObject, type SetStateAction } from 'react'

interface PlayerKeyboardOptions {
  mode: 'inline' | 'mpv'
  videoRef: RefObject<HTMLVideoElement | null>
  drawerOpen: boolean
  setDrawerOpen: Dispatch<SetStateAction<boolean>>
  showShortcuts: boolean
  setShowShortcuts: Dispatch<SetStateAction<boolean>>
  volume: number
  handleVolume: (volume: number) => void
  toggleMute: () => void
  toggleFullscreen: () => void
  handleClose: () => void
}

/** Atalhos e precedência de Escape isolados do ciclo de playback. */
export function usePlayerKeyboard(options: PlayerKeyboardOptions): void {
  const {
    mode, videoRef, drawerOpen, setDrawerOpen, showShortcuts, setShowShortcuts,
    volume, handleVolume, toggleMute, toggleFullscreen, handleClose,
  } = options
  useEffect(() => {
    if (mode !== 'inline') return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing || event.key === 'Process') return
      const key = event.key
      if (key === 'Escape') {
        event.preventDefault()
        if (showShortcuts) { setShowShortcuts(false); return }
        if (drawerOpen) { setDrawerOpen(false); return }
        handleClose()
        return
      }
      if (key === 'm' || key === 'M') {
        event.preventDefault(); toggleMute(); return
      }
      if (key === 'f' || key === 'F') {
        event.preventDefault(); toggleFullscreen(); return
      }
      if (key === '?') {
        event.preventDefault(); setShowShortcuts(value => !value); return
      }
      if (key === 'ArrowUp' || key === 'ArrowDown') {
        event.preventDefault()
        handleVolume(Math.max(0, Math.min(1, volume + (key === 'ArrowUp' ? 0.1 : -0.1))))
        return
      }
      if (key === 'ArrowLeft' || key === 'ArrowRight') {
        const video = videoRef.current
        if (!video || !Number.isFinite(video.duration)) return
        event.preventDefault()
        const delta = key === 'ArrowLeft' ? -10 : 10
        video.currentTime = Math.max(0, Math.min(video.duration, video.currentTime + delta))
        return
      }
      if (key !== ' ') return
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLButtonElement) return
      event.preventDefault()
      const video = videoRef.current
      if (!video) return
      if (video.paused) void video.play().catch(() => {})
      else video.pause()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [
    drawerOpen, handleClose, handleVolume, mode, setDrawerOpen, setShowShortcuts,
    showShortcuts, toggleFullscreen, toggleMute, videoRef, volume,
  ])
}
