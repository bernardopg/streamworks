import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { RefObject } from 'react'
import { Captions } from 'lucide-react'
import { apiBase } from '@/api/client'
import type { SubtitleTrack } from '@/types'

// ADD-06: legendas externas (dos addons) no player. O servidor entrega cada
// legenda já em WebVTT; aqui elas viram <track> no <video> que está tocando.
// O navegador só carrega e cronometra as falas (modo `hidden`): quem desenha é
// este componente, porque o desenho nativo cai embaixo da barra de controles
// e não aceita o estilo do Hub. O texto entra como texto puro.

const STORAGE_KEY = 'iptv_subtitle_label'

function storedLabel(): string {
  try {
    return window.localStorage.getItem(STORAGE_KEY) ?? ''
  } catch {
    return ''
  }
}

function storeLabel(label: string): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, label)
  } catch { /* armazenamento indisponível: a escolha vale só nesta sessão */ }
}

/**
 * Texto das falas ativas, sem a marcação de estilo do WebVTT (`<i>`, `<c.cor>`).
 * Quem tira a marcação é o analisador do próprio navegador (`getCueAsHTML`);
 * o resultado é só o texto, e o React o escreve como texto.
 */
function activeLines(track: TextTrack | undefined): string[] {
  const cues = track?.activeCues
  if (!cues) return []
  return (Array.from(cues) as VTTCue[])
    .map(cue => (typeof cue.getCueAsHTML === 'function' ? cue.getCueAsHTML().textContent ?? '' : String(cue.text ?? '')).trim())
    .filter(Boolean)
}

interface Props {
  videoRef: RefObject<HTMLVideoElement | null>
  tracks?: SubtitleTrack[]
}

export default function SubtitleControl({ videoRef, tracks }: Props) {
  const list = tracks ?? []
  // Assinatura estável: a lista chega como objeto novo a cada render.
  const signature = list.map(track => track.url).join('\n')
  const [open, setOpen] = useState(false)
  // A última língua escolhida vale para o próximo título que a tiver.
  const [selected, setSelected] = useState(() => {
    const label = storedLabel()
    return label ? list.findIndex(track => track.label === label) : -1
  })
  const elementsRef = useRef<HTMLTrackElement[]>([])
  const [knownSignature, setKnownSignature] = useState(signature)
  if (knownSignature !== signature) {
    setKnownSignature(signature)
    const label = storedLabel()
    setSelected(label ? list.findIndex(track => track.label === label) : -1)
    setOpen(false)
  }

  useEffect(() => {
    const video = videoRef.current
    if (!video || !signature) return undefined
    const elements = signature.split('\n').map((url, index) => {
      const element = document.createElement('track')
      element.kind = 'subtitles'
      element.src = `${apiBase()}${url}`
      element.srclang = list[index]?.lang ?? ''
      element.label = list[index]?.label ?? ''
      video.appendChild(element)
      return element
    })
    elementsRef.current = elements
    return () => {
      elements.forEach(element => element.remove())
      elementsRef.current = []
    }
  }, [signature, videoRef]) // eslint-disable-line react-hooks/exhaustive-deps

  // O alvo do portal é lido junto com as falas, no evento, não no render.
  const [overlay, setOverlay] = useState<{ host: HTMLElement; lines: string[] } | null>(null)
  useEffect(() => {
    elementsRef.current.forEach((element, index) => {
      if (element.track) element.track.mode = index === selected ? 'hidden' : 'disabled'
    })
    const track = elementsRef.current[selected]?.track
    if (!track) return undefined
    const update = () => {
      const host = videoRef.current?.parentElement
      const lines = activeLines(track)
      setOverlay(host && lines.length ? { host, lines } : null)
    }
    track.addEventListener('cuechange', update)
    return () => {
      track.removeEventListener('cuechange', update)
      setOverlay(null)
    }
  }, [selected, signature, videoRef])

  if (list.length === 0) return null

  const choose = (index: number) => {
    setSelected(index)
    storeLabel(index >= 0 ? list[index].label : '')
    setOpen(false)
  }

  return (
    <div className="relative">
      <button
        onClick={() => setOpen(value => !value)}
        aria-label="Legendas"
        aria-haspopup="menu"
        aria-expanded={open}
        title="Legendas"
        className={`flex h-11 w-11 items-center justify-center rounded-lg hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40 ${selected >= 0 ? 'text-violet-300' : 'text-white'}`}
      >
        <Captions size={20} />
      </button>
      {overlay && createPortal(
        <div data-testid="subtitle-overlay" className="pointer-events-none absolute inset-x-0 bottom-[14%] z-10 flex justify-center px-6">
          <p className="max-w-[80%] whitespace-pre-line rounded-lg bg-black/60 px-3 py-1 text-center text-[clamp(1rem,2.4vw,2.2rem)] font-semibold leading-snug text-white [text-shadow:0_1px_2px_rgba(0,0,0,0.9)]">
            {overlay.lines.join('\n')}
          </p>
        </div>,
        overlay.host,
      )}
      {open && (
        <div role="menu" aria-label="Legendas" className="absolute bottom-full right-0 z-30 mb-2 max-h-64 w-56 overflow-y-auto rounded-xl border border-white/10 bg-[#0b0b12]/95 p-1 shadow-2xl backdrop-blur">
          <button role="menuitemradio" aria-checked={selected < 0} onClick={() => choose(-1)} className={`flex min-h-10 w-full items-center rounded-lg px-3 text-left text-sm ${selected < 0 ? 'bg-violet-500/20 text-white' : 'text-ink-300 hover:bg-white/5'}`}>Desligadas</button>
          {list.map((track, index) => (
            <button key={track.url} role="menuitemradio" aria-checked={selected === index} onClick={() => choose(index)} className={`flex min-h-10 w-full items-center justify-between gap-2 rounded-lg px-3 text-left text-sm ${selected === index ? 'bg-violet-500/20 text-white' : 'text-ink-300 hover:bg-white/5'}`}>
              <span className="truncate">{track.label}</span>
              {track.source && <span className="flex-shrink-0 text-[10px] text-ink-500">{track.source}</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
