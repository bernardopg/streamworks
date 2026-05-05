import { useEffect, useRef, useState, useCallback } from 'react'
import Hls from 'hls.js'
import mpegts from 'mpegts.js'
import type { Channel } from '@/types'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import { proxyUrl } from '@/api/client'
import { useAppContext } from '@/context/AppContext'

interface Props {
  channel: Channel
  mode: 'inline' | 'mpv'
  onClose: () => void
  onSwitchMode: (mode: 'inline' | 'mpv') => void
}

type Status = 'loading' | 'playing' | 'error' | 'mpv'

function looksHls(url: string): boolean {
  return /\.m3u8($|\?)/i.test(url)
}

function looksMpegTs(url: string): boolean {
  // Só marca como MPEG-TS quando .ts aparece no fim do pathname (com ponto).
  try {
    return /\.ts$/i.test(new URL(url).pathname)
  } catch {
    return /\.ts($|\?)/i.test(url)
  }
}

function looksMp4(url: string): boolean {
  try {
    return /\.(mp4|mkv|avi|mov|webm)($|\?)/i.test(new URL(url).pathname)
  } catch {
    return /\.(mp4|mkv|avi|mov|webm)($|\?)/i.test(url)
  }
}

export default function VideoPlayer({ channel, mode, onClose, onSwitchMode }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const hlsRef = useRef<Hls | null>(null)
  const mpegtsRef = useRef<mpegts.Player | null>(null)
  const [status, setStatus] = useState<Status>('loading')
  const [errorMsg, setErrorMsg] = useState('')
  const [volume, setVolume] = useState(1)
  const [muted, setMuted] = useState(false)
  const [fullscreen, setFullscreen] = useState(false)
  const { mpvAvailable } = useAppContext()

  const destroyPlayers = useCallback(() => {
    if (hlsRef.current) { hlsRef.current.destroy(); hlsRef.current = null }
    if (mpegtsRef.current) { mpegtsRef.current.destroy(); mpegtsRef.current = null }
  }, [])

  const loadInline = useCallback(() => {
    const video = videoRef.current
    if (!video) return
    destroyPlayers()
    setStatus('loading')
    setErrorMsg('')

    const url = channel.url
    const proxied = proxyUrl(url)  // iptv://stream?url=...

    const showError = (msg: string) => {
      setStatus('error')
      setErrorMsg(msg)
    }

    // ── MPEG-TS via mpegts.js ──────────────────────────────────────────────
    const tryMpegTs = (src: string, onFail: () => void) => {
      if (!mpegts.isSupported()) {
        onFail(); return
      }
      const player = mpegts.createPlayer(
        { type: 'mpegts', url: src, isLive: true },
        { enableWorker: true, liveBufferLatencyChasing: true },
      )
      mpegtsRef.current = player
      player.attachMediaElement(video)
      player.load()
      player.on(mpegts.Events.ERROR, (_type: string, _data: unknown) => {
        player.destroy()
        mpegtsRef.current = null
        onFail()
      })
      video.play().catch(() => {})
    }

    // ── HLS via HLS.js ─────────────────────────────────────────────────────
    const tryHls = (src: string, onFail: () => void) => {
      if (!Hls.isSupported()) { onFail(); return }
      const hls = new Hls({
        enableWorker: true,
        lowLatencyMode: true,
        maxBufferLength: 30,
        // Desabilita verificação CORS — iptv:// já serve com CORS headers
        xhrSetup: (xhr) => { xhr.withCredentials = false },
      })
      hlsRef.current = hls
      hls.loadSource(src)
      hls.attachMedia(video)
      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        video.play().catch(() => {})
        setStatus('playing')
      })
      hls.on(Hls.Events.ERROR, (_e, data) => {
        if (!data.fatal) return
        hls.destroy()
        hlsRef.current = null
        onFail()
      })
    }

    // ── Cascata de detecção e fallback ─────────────────────────────────────
    // MP4/MKV/etc → video.src nativo (Electron suporta)
    // .ts explícito → mpegts.js direto
    // HLS / sem extensão → HLS.js → mpegts.js → video.src nativo → erro

    const tryNative = (src: string, onFail: () => void) => {
      const v = video
      const onErr = () => { v.removeEventListener('error', onErr); onFail() }
      v.addEventListener('error', onErr, { once: true })
      v.src = src
      v.play().catch(() => {})
    }

    if (looksMp4(url)) {
      // Arquivo MP4/vídeo progressivo — usa src nativo via proxy
      tryNative(proxied, () =>
        tryNative(url, () =>
          showError('Arquivo de vídeo indisponível.')
        )
      )
    } else if (looksMpegTs(url) && !looksHls(url)) {
      // URL claramente MPEG-TS
      tryMpegTs(proxied, () =>
        tryMpegTs(url, () =>
          showError('Stream indisponível. Verifique a fonte ou abra no mpv.')
        )
      )
    } else {
      // HLS ou URL sem extensão (maioria dos canais IPTV)
      tryHls(proxied, () =>
        tryMpegTs(proxied, () =>
          tryMpegTs(url, () =>
            showError('Stream indisponível ou formato não suportado. Tente abrir no mpv.')
          )
        )
      )
    }
  }, [channel.url, destroyPlayers])

  const openMpv = useCallback(async () => {
    setStatus('mpv')
    if (window.electron) {
      await window.electron.mpvPlay(channel.url, channel.title)
    }
  }, [channel])

  useEffect(() => {
    if (mode === 'mpv') {
      openMpv()
    } else {
      loadInline()
    }
    return destroyPlayers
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
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3 bg-bg-surface/80 backdrop-blur-md border-b border-violet-600/10 flex-shrink-0">
        <div className="flex items-center gap-4">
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

          {mpvAvailable && (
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
          )}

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
            <button onClick={openMpv} className="btn-ghost text-sm">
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
              muted={muted}
              onPlay={() => setStatus('playing')}
            />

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
                  {mpvAvailable && (
                    <button onClick={() => onSwitchMode('mpv')} className="btn-violet text-sm">Abrir no mpv</button>
                  )}
                </div>
              </div>
            )}

            {status === 'playing' && (
              <div className="absolute bottom-0 inset-x-0 p-4 bg-gradient-to-t from-black/80 to-transparent
                              opacity-0 hover:opacity-100 transition-opacity duration-300 flex items-center gap-4">
                <button onClick={toggleMute} className="text-white text-sm w-6 text-center">
                  {muted ? '🔇' : volume > 0.5 ? '🔊' : '🔉'}
                </button>
                <input
                  type="range" min={0} max={1} step={0.05}
                  value={muted ? 0 : volume}
                  onChange={e => handleVolume(Number(e.target.value))}
                  className="w-24 accent-violet-500"
                />
                <div className="flex-1" />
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
