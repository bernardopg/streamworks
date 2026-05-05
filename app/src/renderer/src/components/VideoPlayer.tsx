import { useEffect, useRef, useState, useCallback } from 'react'
import Hls from 'hls.js'
import mpegts from 'mpegts.js'
import type { Channel, StreamProbeResult } from '@/types'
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

type Status = 'probing' | 'loading' | 'playing' | 'error' | 'mpv'
type StreamKind = 'hls' | 'mpegts' | 'progressive' | 'external' | 'unknown'

function urlPath(url: string): string {
  try {
    return new URL(url).pathname.toLowerCase()
  } catch {
    return url.split(/[?#]/)[0].toLowerCase()
  }
}

function hasAnySuffix(url: string, suffixes: string[]): boolean {
  const path = urlPath(url)
  return suffixes.some(suffix => path.endsWith(suffix))
}

function looksHls(url: string): boolean {
  const value = url.toLowerCase()
  return hasAnySuffix(url, ['.m3u8', '.m3u'])
    || /[?&](?:type|format|output)=(?:hls|m3u8?)\b/i.test(value)
    || value.includes('m3u8')
}

function looksMpegTs(url: string): boolean {
  return hasAnySuffix(url, ['.ts', '.m2ts', '.mpegts'])
    || /[?&](?:type|format|output)=(?:mpegts|mpeg-ts|ts)\b/i.test(url)
}

function looksProgressive(url: string): boolean {
  return hasAnySuffix(url, ['.mp4', '.m4v', '.webm', '.mov', '.mkv', '.avi', '.mpg', '.mpeg', '.flv', '.3gp'])
}

function detectKind(url: string): StreamKind {
  const trimmed = url.trim()
  if (/^(rtmp|rtsp):\/\//i.test(trimmed)) return 'external'
  if (looksHls(trimmed)) return 'hls'
  if (looksMpegTs(trimmed)) return 'mpegts'
  if (looksProgressive(trimmed)) return 'progressive'
  return 'unknown'
}

function kindLabel(kind: StreamKind): string {
  switch (kind) {
    case 'hls': return 'HLS'
    case 'mpegts': return 'MPEG-TS live'
    case 'progressive': return 'Vídeo progressivo'
    case 'external': return 'Player externo'
    default: return 'Stream detectado'
  }
}

function probeFailureMessage(probe: StreamProbeResult, kind: StreamKind): string {
  if (probe.status) {
    if (probe.status >= 500) {
      return `A origem respondeu HTTP ${probe.status} antes do player carregar. Este source provavelmente está fora do ar agora; tente outro canal/source ou abra no mpv para confirmar.`
    }
    if (probe.status === 401 || probe.status === 403) {
      return `A origem recusou acesso com HTTP ${probe.status}. O link pode exigir token, referer ou estar bloqueado para este ambiente.`
    }
    if (probe.status === 404 || probe.status === 410) {
      return `A origem respondeu HTTP ${probe.status}. O link parece removido ou expirado.`
    }
    return `A origem respondeu HTTP ${probe.status}. O player não vai insistir para evitar o loop de conecta/desconecta.`
  }
  if (probe.error) {
    return `Não consegui validar a origem (${probe.error}). ${kind === 'mpegts' ? 'Streams MPEG-TS live costumam cair quando a fonte está instável.' : 'A fonte pode estar instável ou bloqueada.'}`
  }
  return 'A fonte não respondeu de forma reproduzível agora.'
}

export default function VideoPlayer({ channel, mode, onClose, onSwitchMode }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const hlsRef = useRef<Hls | null>(null)
  const mpegtsRef = useRef<mpegts.Player | null>(null)
  const loadSeqRef = useRef(0)
  const [status, setStatus] = useState<Status>('loading')
  const [errorMsg, setErrorMsg] = useState('')
  const [connectionNote, setConnectionNote] = useState('')
  const [volume, setVolume] = useState(1)
  const [muted, setMuted] = useState(false)
  const [fullscreen, setFullscreen] = useState(false)
  const { mpvAvailable } = useAppContext()
  const streamKind = detectKind(channel.url)

  const destroyPlayers = useCallback(() => {
    if (hlsRef.current) { hlsRef.current.destroy(); hlsRef.current = null }
    if (mpegtsRef.current) { mpegtsRef.current.destroy(); mpegtsRef.current = null }
    const video = videoRef.current
    if (video) {
      video.pause()
      video.removeAttribute('src')
      video.load()
    }
  }, [])

  const loadInline = useCallback(async () => {
    const video = videoRef.current
    if (!video) return

    const seq = ++loadSeqRef.current
    destroyPlayers()
    setStatus('probing')
    setErrorMsg('')
    setConnectionNote('Verificando se a origem responde antes de abrir o player...')

    const url = channel.url.trim()
    const kind = detectKind(url)
    const proxied = proxyUrl(url)

    const stillCurrent = () => loadSeqRef.current === seq
    const showError = (msg: string) => {
      if (!stillCurrent()) return
      destroyPlayers()
      setStatus('error')
      setConnectionNote(kindLabel(kind))
      setErrorMsg(msg)
    }

    if (!url) {
      showError('Canal sem URL de reprodução.')
      return
    }

    if (kind === 'external') {
      if (mpvAvailable) {
        onSwitchMode('mpv')
      } else {
        showError('RTMP/RTSP precisam de player externo. Instale mpv ou abra por outro player.')
      }
      return
    }

    if (window.electron?.streamProbe) {
      const probe = await window.electron.streamProbe(url).catch((err): StreamProbeResult => ({
        ok: false,
        error: err instanceof Error ? err.message : String(err),
      }))
      if (!stillCurrent()) return
      if (!probe.ok) {
        showError(probeFailureMessage(probe, kind))
        return
      }
      const statusLabel = probe.status ? `HTTP ${probe.status}` : 'origem respondeu'
      setConnectionNote(`${kindLabel(kind)} · ${statusLabel}${probe.contentType ? ` · ${probe.contentType.split(';')[0]}` : ''}`)
    } else {
      setConnectionNote(`${kindLabel(kind)} · sem probe nativo`)
    }

    if (!stillCurrent()) return
    setStatus('loading')

    const finalError = () => showError(
      mpvAvailable
        ? `Não consegui estabilizar este ${kindLabel(kind)} no player embutido. Se a origem estiver viva, o mpv costuma lidar melhor com streams live instáveis.`
        : `Não consegui estabilizar este ${kindLabel(kind)} no player embutido. A fonte pode estar fora do ar ou exigir um player externo.`
    )

    const markReady = () => {
      if (!stillCurrent()) return
      setStatus('playing')
    }

    const tryMpegTs = (src: string, onFail: () => void) => {
      if (!mpegts.isSupported()) {
        onFail(); return
      }
      let failed = false
      const failOnce = () => {
        if (failed || !stillCurrent()) return
        failed = true
        if (mpegtsRef.current) { mpegtsRef.current.destroy(); mpegtsRef.current = null }
        onFail()
      }
      const player = mpegts.createPlayer(
        { type: 'mpegts', url: src, isLive: true },
        {
          enableWorker: true,
          liveBufferLatencyChasing: true,
          lazyLoad: false,
          reuseRedirectedURL: true,
          autoCleanupSourceBuffer: true,
        },
      )
      mpegtsRef.current = player
      player.attachMediaElement(video)
      player.on(mpegts.Events.ERROR, failOnce)
      video.addEventListener('canplay', markReady, { once: true })
      video.addEventListener('playing', markReady, { once: true })
      player.load()
      video.play().catch(() => {})
    }

    const tryHls = (src: string, onFail: () => void) => {
      if (!Hls.isSupported()) { onFail(); return }
      let failed = false
      const failOnce = () => {
        if (failed || !stillCurrent()) return
        failed = true
        if (hlsRef.current) { hlsRef.current.destroy(); hlsRef.current = null }
        onFail()
      }
      const hls = new Hls({
        enableWorker: true,
        lowLatencyMode: true,
        maxBufferLength: 18,
        backBufferLength: 12,
        liveSyncDurationCount: 3,
        manifestLoadingMaxRetry: 1,
        levelLoadingMaxRetry: 1,
        fragLoadingMaxRetry: 1,
        xhrSetup: (xhr) => { xhr.withCredentials = false },
      })
      hlsRef.current = hls
      hls.loadSource(src)
      hls.attachMedia(video)
      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        video.play().catch(() => {})
        markReady()
      })
      hls.on(Hls.Events.ERROR, (_e, data) => {
        if (data.fatal) failOnce()
      })
    }

    const tryNative = (src: string, onFail: () => void) => {
      const cleanup = () => {
        video.removeEventListener('error', onErr)
        video.removeEventListener('loadedmetadata', onReady)
        video.removeEventListener('canplay', onReady)
      }
      const onErr = () => { cleanup(); onFail() }
      const onReady = () => { cleanup(); markReady() }
      video.addEventListener('error', onErr, { once: true })
      video.addEventListener('loadedmetadata', onReady, { once: true })
      video.addEventListener('canplay', onReady, { once: true })
      video.src = src
      video.play().catch(() => {})
    }

    if (kind === 'hls') {
      tryHls(proxied, finalError)
    } else if (kind === 'mpegts') {
      tryMpegTs(proxied, finalError)
    } else if (kind === 'progressive') {
      tryNative(proxied, finalError)
    } else {
      tryHls(proxied, () => tryMpegTs(proxied, () => tryNative(proxied, finalError)))
    }
  }, [channel.url, destroyPlayers, mpvAvailable, onSwitchMode])

  const openMpv = useCallback(async () => {
    loadSeqRef.current += 1
    destroyPlayers()
    setStatus('mpv')
    setErrorMsg('')
    setConnectionNote('Entregando stream para o mpv...')
    try {
      if (!window.electron) throw new Error('API Electron indisponível')
      const result = await window.electron.mpvPlay(channel.url, channel.title)
      if (!result.ok) throw new Error(result.error || 'mpv não retornou sucesso')
      setConnectionNote('mpv abriu em uma janela externa')
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err)
      setStatus('error')
      setConnectionNote('mpv falhou')
      setErrorMsg(`Não foi possível abrir no mpv: ${msg}`)
    }
  }, [channel, destroyPlayers])

  useEffect(() => {
    if (mode === 'mpv') {
      void openMpv()
    } else {
      void loadInline()
    }
    return () => {
      loadSeqRef.current += 1
      destroyPlayers()
    }
  }, [mode, channel.id, loadInline, openMpv, destroyPlayers])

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
      void container.requestFullscreen()
      setFullscreen(true)
    } else {
      void document.exitFullscreen()
      setFullscreen(false)
    }
  }

  return (
    <div
      id="player-container"
      className="fixed inset-0 z-50 flex bg-[#050508]/98 text-ink-100 animate-fade-in"
    >
      <aside className="hidden w-80 flex-shrink-0 flex-col border-r border-white/10 bg-bg-surface/80 p-5 backdrop-blur-xl lg:flex">
        <div className="mb-5 flex items-center justify-between">
          <span className="rounded-full border border-violet-500/25 bg-violet-500/10 px-3 py-1 text-[10px] font-black uppercase tracking-[0.24em] text-violet-200">
            Playback
          </span>
          <button
            onClick={onClose}
            className="flex h-9 w-9 items-center justify-center rounded-xl border border-white/10 text-ink-400 transition hover:border-white/25 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            aria-label="Fechar player"
          >
            ✕
          </button>
        </div>

        <div className="relative mb-5 aspect-square overflow-hidden rounded-3xl border border-white/10 bg-bg-elevated shadow-card">
          <ChannelLogo channel={channel} className="h-full w-full" size="lg" />
          <div className="absolute inset-0 bg-gradient-to-t from-black/70 via-transparent to-transparent" />
          <div className="absolute bottom-3 left-3 right-3 flex items-center gap-2">
            <QualityBadge quality={channel.quality} />
            <span className="min-w-0 truncate rounded-md border border-white/10 bg-black/40 px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-ink-300">
              {kindLabel(streamKind)}
            </span>
          </div>
        </div>

        <h2 className="mb-2 text-2xl font-black leading-tight tracking-tight text-white line-clamp-2">{channel.title}</h2>
        <div className="mb-4 flex flex-wrap gap-2 text-xs text-ink-400">
          {channel.group && <span className="rounded-full border border-white/10 px-2.5 py-1">{channel.group}</span>}
          {channel.source && <span className="rounded-full border border-white/10 px-2.5 py-1 font-mono">{channel.source}</span>}
        </div>

        <div className="mb-5 rounded-2xl border border-white/10 bg-black/20 p-3">
          <div className="mb-1 text-[10px] font-black uppercase tracking-[0.18em] text-ink-500">Conexão</div>
          <div className="text-sm leading-relaxed text-ink-300">{connectionNote || kindLabel(streamKind)}</div>
        </div>

        <div className="mt-auto grid gap-2">
          <button onClick={() => void loadInline()} className="btn-violet justify-center text-sm">
            Testar no player interno
          </button>
          {mpvAvailable && (
            <button onClick={() => onSwitchMode('mpv')} className="btn-ghost justify-center text-sm">
              Abrir no mpv
            </button>
          )}
          <p className="pt-2 text-xs leading-relaxed text-ink-600">
            Se vários canais falharem, a lista precisa de nova validação. O app agora para em HTTP 4xx/5xx para não insistir em source morto.
          </p>
        </div>
      </aside>

      <main className="flex min-w-0 flex-1 flex-col">
        <div className="flex flex-shrink-0 items-center justify-between border-b border-white/10 bg-bg-base/90 px-4 py-3 lg:hidden">
          <div className="min-w-0">
            <div className="truncate text-sm font-bold text-white">{channel.title}</div>
            <div className="truncate text-xs text-ink-500">{connectionNote || kindLabel(streamKind)}</div>
          </div>
          <button onClick={onClose} className="ml-3 flex h-9 w-9 items-center justify-center rounded-xl border border-white/10 text-ink-300" aria-label="Fechar player">✕</button>
        </div>

        <div className="relative flex-1 overflow-hidden bg-black">
          {mode === 'mpv' ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-5 bg-[radial-gradient(circle_at_center,rgba(16,185,129,0.12),transparent_45%),#050508] px-6 text-center">
              <div className="h-24 w-24 overflow-hidden rounded-3xl border border-emerald-500/25 shadow-emerald">
                <ChannelLogo channel={channel} className="h-full w-full" size="lg" />
              </div>
              <div>
                <div className="mb-2 text-2xl font-black text-white">{channel.title}</div>
                <div className="inline-flex items-center gap-2 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-3 py-1 text-sm text-emerald-300">
                  <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
                  {status === 'error' ? 'mpv não abriu' : 'Reproduzindo no mpv'}
                </div>
              </div>
              {status === 'error' && <p className="max-w-lg text-sm leading-relaxed text-ink-400">{errorMsg}</p>}
              <div className="flex flex-wrap justify-center gap-3">
                <button onClick={() => void openMpv()} className="btn-violet text-sm">Reabrir no mpv</button>
                <button onClick={() => onSwitchMode('inline')} className="btn-ghost text-sm">Voltar ao player interno</button>
              </div>
            </div>
          ) : (
            <>
              <video
                ref={videoRef}
                className="h-full w-full object-contain"
                controls={false}
                playsInline
                muted={muted}
                onPlay={() => setStatus('playing')}
              />

              {(status === 'probing' || status === 'loading') && (
                <div className="absolute inset-0 flex items-center justify-center bg-[radial-gradient(circle_at_center,rgba(124,58,237,0.16),transparent_42%),rgba(5,5,8,0.94)] px-6">
                  <div className="max-w-md rounded-3xl border border-white/10 bg-bg-surface/85 p-6 text-center shadow-card backdrop-blur-xl">
                    <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border border-violet-500/25 bg-violet-500/10">
                      <div className="h-7 w-7 rounded-full border-2 border-violet-400 border-t-transparent animate-spin" />
                    </div>
                    <div className="mb-1 text-lg font-black text-white">
                      {status === 'probing' ? 'Validando origem' : 'Abrindo stream'}
                    </div>
                    <p className="text-sm leading-relaxed text-ink-400">{connectionNote || 'Testando a fonte antes de conectar o player.'}</p>
                  </div>
                </div>
              )}

              {status === 'error' && (
                <div className="absolute inset-0 flex items-center justify-center bg-[radial-gradient(circle_at_center,rgba(239,68,68,0.10),transparent_45%),rgba(5,5,8,0.96)] px-6">
                  <div className="w-full max-w-xl rounded-3xl border border-red-500/20 bg-bg-surface/90 p-6 text-center shadow-card backdrop-blur-xl">
                    <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border border-red-500/25 bg-red-500/10 text-2xl">!</div>
                    <div className="mb-1 text-xl font-black text-white">Fonte indisponível</div>
                    <div className="mb-4 text-xs font-bold uppercase tracking-[0.22em] text-red-300/80">{connectionNote || kindLabel(streamKind)}</div>
                    <p className="mx-auto mb-5 max-w-lg text-sm leading-relaxed text-ink-400">{errorMsg}</p>
                    <div className="flex flex-wrap justify-center gap-3">
                      <button onClick={() => void loadInline()} className="btn-ghost text-sm">Testar novamente</button>
                      {mpvAvailable && <button onClick={() => onSwitchMode('mpv')} className="btn-violet text-sm">Abrir no mpv</button>}
                      <button onClick={onClose} className="rounded-lg border border-white/10 px-5 py-2.5 text-sm font-semibold text-ink-300 transition hover:border-white/25 hover:text-white">Escolher outro canal</button>
                    </div>
                  </div>
                </div>
              )}

              {status === 'playing' && (
                <div className="absolute inset-x-0 bottom-0 flex items-center gap-4 bg-gradient-to-t from-black/80 to-transparent p-4 opacity-0 transition-opacity duration-300 hover:opacity-100 focus-within:opacity-100">
                  <button onClick={toggleMute} className="w-8 text-center text-sm text-white" aria-label="Alternar mudo">
                    {muted ? '🔇' : volume > 0.5 ? '🔊' : '🔉'}
                  </button>
                  <input
                    type="range" min={0} max={1} step={0.05}
                    value={muted ? 0 : volume}
                    onChange={e => handleVolume(Number(e.target.value))}
                    className="w-28 accent-violet-500"
                    aria-label="Volume"
                  />
                  <div className="min-w-0 flex-1 truncate text-xs text-ink-300">{connectionNote}</div>
                  <button onClick={toggleFullscreen} className="rounded-lg border border-white/15 px-3 py-1.5 text-sm text-white" aria-label="Tela cheia">
                    {fullscreen ? 'Sair da tela cheia' : 'Tela cheia'}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  )
}
