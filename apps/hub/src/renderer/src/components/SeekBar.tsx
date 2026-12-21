import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from 'react'

interface Props {
  videoRef: RefObject<HTMLVideoElement | null>
  position: number
  duration: number
  onSeek: (seconds: number) => void
  deferScrub?: boolean
  formatTime: (seconds: number) => string
}

const PREVIEW_WIDTH = 176

/**
 * Timeline de VOD no estilo YouTube/Netflix: hover mostra timestamp e frame do
 * ponto; clicar pausa, arrastar faz scrub e soltar retoma se estava tocando.
 */
export default function SeekBar({ videoRef, position, duration, onSeek, deferScrub, formatTime }: Props) {
  const trackRef = useRef<HTMLDivElement>(null)
  const previewRef = useRef<HTMLVideoElement>(null)
  const resumeAfterScrubRef = useRef(false)
  const [hoverTime, setHoverTime] = useState<number | null>(null)
  const [scrubTime, setScrubTime] = useState<number | null>(null)
  const [previewSrc, setPreviewSrc] = useState('')
  const [previewReady, setPreviewReady] = useState(false)

  const timeAt = useCallback((clientX: number) => {
    const rect = trackRef.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0) return 0
    return Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)) * duration
  }, [duration])

  // O frame de preview usa um segundo <video> na mesma URL. Só dá para fazer
  // isso com fonte progressiva: blob: de MSE (hls.js/mpegts.js/dash.js) não é
  // reabrível. A conexão extra só existe enquanto o mouse está na timeline —
  // painéis Xtream com limite de 1 conexão podem recusar e o preview some.
  const openPreview = useCallback(() => {
    const src = videoRef.current?.currentSrc ?? ''
    if (deferScrub || !src || src.startsWith('blob:') || src.includes('mode=hls-')) return
    setPreviewSrc(src)
  }, [videoRef, deferScrub])

  const closePreview = useCallback(() => {
    setPreviewSrc('')
    setPreviewReady(false)
  }, [])

  const shownTime = scrubTime ?? hoverTime

  useEffect(() => {
    const preview = previewRef.current
    if (!preview || shownTime == null || !previewSrc) return
    // Durante um seek o próximo currentTime cancela o anterior; o frame final
    // chega no último `seeked`, sem enfileirar dezenas de range requests.
    preview.currentTime = shownTime
  }, [shownTime, previewSrc])

  // A captura só segura o arraste fora da trilha; sem ela o scrub funciona.
  // set/releasePointerCapture lançam NotFoundError quando o ponteiro já não
  // está ativo (pointercancel, eventos sintéticos, jsdom 31.3+), e isso não
  // pode impedir o seek nem a retomada do vídeo.
  const capturePointer = (target: HTMLDivElement, pointerId: number, capture: boolean) => {
    try {
      if (capture) target.setPointerCapture?.(pointerId)
      else target.releasePointerCapture?.(pointerId)
    } catch {
      // ponteiro inativo: segue sem captura
    }
  }

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return
    event.preventDefault()
    capturePointer(event.currentTarget, event.pointerId, true)
    const video = videoRef.current
    resumeAfterScrubRef.current = Boolean(video && !video.paused)
    video?.pause()
    const time = timeAt(event.clientX)
    setScrubTime(time)
    if (!deferScrub) onSeek(time)
  }

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const time = timeAt(event.clientX)
    if (scrubTime == null) {
      setHoverTime(time)
      return
    }
    setScrubTime(time)
    // O vídeo principal acompanha o arraste, mas sem empilhar seeks enquanto
    // o anterior ainda busca bytes; o soltar sempre confirma a posição final.
    if (!deferScrub && !videoRef.current?.seeking) onSeek(time)
  }

  const onPointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (scrubTime == null) return
    capturePointer(event.currentTarget, event.pointerId, false)
    const time = timeAt(event.clientX)
    onSeek(time)
    setScrubTime(null)
    // Soltar fora da trilha fecha o tooltip; dentro, ele continua no ponto.
    const rect = event.currentTarget.getBoundingClientRect()
    const inside = event.clientX >= rect.left && event.clientX <= rect.right
      && event.clientY >= rect.top && event.clientY <= rect.bottom
    if (inside) setHoverTime(time)
    else { setHoverTime(null); closePreview() }
    if (resumeAfterScrubRef.current) void videoRef.current?.play().catch(() => {})
  }

  const current = scrubTime ?? position
  const percent = duration > 0 ? (Math.min(current, duration) / duration) * 100 : 0
  const shownPercent = shownTime != null && duration > 0 ? (shownTime / duration) * 100 : 0
  // Tooltip preso às bordas da trilha para não vazar do player.
  const tooltipLeft = `clamp(${PREVIEW_WIDTH / 2}px, ${shownPercent}%, calc(100% - ${PREVIEW_WIDTH / 2}px))`
  const active = shownTime != null

  return (
    <div
      ref={trackRef}
      role="slider"
      tabIndex={0}
      aria-label="Posição do vídeo"
      aria-valuemin={0}
      aria-valuemax={Math.round(duration)}
      aria-valuenow={Math.round(current)}
      aria-valuetext={`${formatTime(current)} de ${formatTime(duration)}`}
      className="group relative flex h-6 min-w-0 flex-1 cursor-pointer touch-none items-center focus:outline-none"
      onPointerEnter={openPreview}
      onPointerLeave={() => { if (scrubTime == null) { setHoverTime(null); closePreview() } }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
    >
      <div className={`relative w-full rounded-full bg-white/20 transition-[height] ${active ? 'h-1.5' : 'h-1'} group-focus-visible:h-1.5`}>
        {active && (
          <div className="absolute inset-y-0 left-0 rounded-full bg-white/30" style={{ width: `${shownPercent}%` }} />
        )}
        <div className="absolute inset-y-0 left-0 rounded-full bg-violet-500" style={{ width: `${percent}%` }} />
        <div
          className={`absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-violet-400 shadow transition-transform ${
            active || scrubTime != null ? 'scale-100' : 'scale-0 group-hover:scale-100 group-focus-visible:scale-100'
          }`}
          style={{ left: `${percent}%` }}
        />
      </div>
      {active && (
        <div
          className="pointer-events-none absolute bottom-full mb-3 flex -translate-x-1/2 flex-col items-center gap-1"
          style={{ left: tooltipLeft }}
          data-testid="seek-preview"
        >
          {previewSrc && (
            <video
              ref={previewRef}
              src={previewSrc}
              muted
              playsInline
              preload="metadata"
              onSeeked={() => setPreviewReady(true)}
              onError={closePreview}
              className={`aspect-video rounded-md border border-white/20 bg-black object-cover shadow-card ${previewReady ? '' : 'invisible'}`}
              style={{ width: PREVIEW_WIDTH }}
            />
          )}
          <span className="rounded bg-black/80 px-2 py-0.5 font-mono text-xs text-white">{formatTime(shownTime ?? 0)}</span>
        </div>
      )}
    </div>
  )
}
