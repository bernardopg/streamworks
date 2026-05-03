import { useEffect, useRef, useState, useCallback } from 'react'
import Hls from 'hls.js'
import type { Channel } from '@/types'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import { apiPlay, proxyUrl } from '@/api/client'

interface Props {
  channel: Channel
  mode: 'inline' | 'mpv'
  onClose: () => void
  onSwitchMode: (mode: 'inline' | 'mpv') => void
}

type Status = 'loading' | 'playing' | 'error' | 'mpv'

export default function VideoPlayer({ channel, mode, onClose, onSwitchMode }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const hlsRef = useRef<Hls | null>(null)
  const [status, setStatus] = useState<Status>('loading')
  const [errorMsg, setErrorMsg] = useState('')
  const [volume, setVolume] = useState(1)
  const [muted, setMuted] = useState(false)
  const [fullscreen, setFullscreen] = useState(false)

  const destroyHls = useCallback(() => {
    if (hlsRef.current) {
      hlsRef.current.destroy()
      hlsRef.current = null
    }
  }, [])

  const loadInline = useCallback(() => {
    const video = videoRef.current
    if (!video) return

    destroyHls()
    setStatus('loading')
    setErrorMsg('')

    const url = channel.url
    const proxied = proxyUrl(url)

    const tryDirect = () => {
      video.src = url
      video.load()
      video.play().catch(() => {
        setStatus('error')
        setErrorMsg('Stream não pôde ser carregado. Tente abrir no mpv.')
      })
    }

    if (Hls.isSupported()) {
      const hls = new Hls({
        enableWorker: true,
        lowLatencyMode: true,
        maxBufferLength: 30,
      })
      hlsRef.current = hls

      // Try proxied first for CORS streams
      hls.loadSource(proxied)
      hls.attachMedia(video)

      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        video.play().catch(() => {})
        setStatus('playing')
      })

      hls.on(Hls.Events.ERROR, (_e, data) => {
        if (data.fatal) {
          // Fallback: try direct URL
          hls.destroy()
          hlsRef.current = null
          tryDirect()
        }
      })
    } else if (video.canPlayType('application/vnd.apple.mpegurl')) {
      video.src = url
      video.addEventListener('loadedmetadata', () => {
        video.play().catch(() => {})
        setStatus('playing')
      }, { once: true })
      video.addEventListener('error', tryDirect, { once: true })
    } else {
      tryDirect()
    }
  }, [channel.url, destroyHls])

  const openMpv = useCallback(async () => {
    setStatus('mpv')
    if (window.electron) {
      await window.electron.mpvPlay(channel.url, channel.title)
    } else {
      await apiPlay(channel.url, channel.title)
    }
  }, [channel])

  useEffect(() => {
    if (mode === 'mpv') {
      openMpv()
    } else {
      loadInline()
    }
    return destroyHls
  }, [mode, channel.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleVolume = (v: number) => {
    setVolume(v)
    if (videoRef.current) videoRef.current.volume = v
  }

  const toggleMute = () => {
    const v = videoRef.current
    if (!v) return
    v.muted = !v.muted
    setMuted(v.muted)
  }

  const toggleFullscreen = () => {
    const container = document.getElementById('player-container')
    if (!container) return
    if (!document.fullscreenElement) {
      container.requestFullscreen()
      setFullscreen(true)
    } else {
      document.exitFullscreen()
      setFullscreen(false)
    }
  }

  return (
    <div
      id="player-container"
      className="fixed inset-0 z-50 bg-bg-base flex flex-col animate-fade-in"
    >
      {/* Header bar */}
      <div className="flex items-center justify-between px-5 py-3 bg-bg-surface/80 backdrop-blur-md border-b border-violet-600/10 flex-shrink-0">
        <div className="flex items-center gap-4">
          {/* Channel logo + info */}
          <div className="w-10 h-10 rounded-lg overflow-hidden border border-violet-600/20 flex-shrink-0">
            <ChannelLogo channel={channel} className="w-full h-full" />
          </div>
          <div>
            <div className="font-semibold text-ink-100 text-sm">{channel.title}</div>
            <div className="flex items-center gap-2">
              <QualityBadge quality={channel.quality} />
              {channel.group && (
                <span className="text-xs text-ink-500">{channel.group}</span>
              )}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* Switch mode buttons */}
          <button
            onClick={() => onSwitchMode('inline')}
            title="Player embutido"
            className={`text-xs px-3 py-1.5 rounded-md border transition-all ${
              mode === 'inline'
                ? 'border-violet-500 bg-violet-600/20 text-violet-300'
                : 'border-ink-700 text-ink-500 hover:text-ink-300'
            }`}
          >
            ▶ Embutido
          </button>
          <button
            onClick={() => onSwitchMode('mpv')}
            title="Abrir no mpv"
            className={`text-xs px-3 py-1.5 rounded-md border transition-all ${
              mode === 'mpv'
                ? 'border-emerald-500 bg-emerald-600/20 text-emerald-300'
                : 'border-ink-700 text-ink-500 hover:text-ink-300'
            }`}
          >
            ⧉ mpv
          </button>

          {/* Close */}
          <button
            onClick={onClose}
            className="w-8 h-8 rounded-lg border border-ink-700 flex items-center justify-center
                       text-ink-400 hover:text-ink-100 hover:border-ink-500 transition-all ml-2"
          >
            ✕
          </button>
        </div>
      </div>

      {/* Player area */}
      <div className="flex-1 relative bg-black overflow-hidden">
        {mode === 'mpv' ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-4">
            <div className="w-20 h-20 rounded-2xl overflow-hidden border border-violet-600/30">
              <ChannelLogo channel={channel} className="w-full h-full" size="lg" />
            </div>
            <div className="text-center">
              <div className="text-lg font-semibold text-ink-100 mb-1">{channel.title}</div>
              <div className="flex items-center gap-2 justify-center">
                <div className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
                <span className="text-sm text-emerald-400">Reproduzindo no mpv</span>
              </div>
            </div>
            <button
              onClick={openMpv}
              className="btn-ghost text-sm"
            >
              Reabrir no mpv
            </button>
          </div>
        ) : (
          <>
            <video
              ref={videoRef}
              className="w-full h-full object-contain"
              controls={false}
              playsInline
              autoPlay
              muted={muted}
              onPlay={() => setStatus('playing')}
              onError={() => {
                setStatus('error')
                setErrorMsg('Erro ao carregar stream.')
              }}
            />

            {/* Status overlays */}
            {status === 'loading' && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-bg-base/80">
                <div className="w-10 h-10 rounded-full border-2 border-violet-500 border-t-transparent animate-spin" />
                <span className="text-sm text-ink-400">Carregando stream...</span>
              </div>
            )}

            {status === 'error' && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-4 bg-bg-base/90">
                <div className="text-4xl">⚠</div>
                <div className="text-center">
                  <div className="text-base font-medium text-ink-200 mb-1">Stream indisponível</div>
                  <div className="text-sm text-ink-500 max-w-xs text-center">{errorMsg}</div>
                </div>
                <div className="flex gap-3">
                  <button onClick={loadInline} className="btn-ghost text-sm">Tentar novamente</button>
                  <button onClick={() => onSwitchMode('mpv')} className="btn-violet text-sm">Abrir no mpv</button>
                </div>
              </div>
            )}

            {/* Custom controls overlay */}
            {status === 'playing' && (
              <div className="absolute bottom-0 inset-x-0 p-4 bg-gradient-to-t from-black/80 to-transparent
                              opacity-0 hover:opacity-100 transition-opacity duration-300 flex items-center gap-4">
                {/* Volume */}
                <button onClick={toggleMute} className="text-white text-sm w-6 text-center">
                  {muted ? '🔇' : volume > 0.5 ? '🔊' : '🔉'}
                </button>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={muted ? 0 : volume}
                  onChange={e => handleVolume(Number(e.target.value))}
                  className="w-24 accent-violet-500"
                />

                {/* Spacer */}
                <div className="flex-1" />

                {/* Fullscreen */}
                <button onClick={toggleFullscreen} className="text-white text-base">
                  {fullscreen ? '⊡' : '⊞'}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
