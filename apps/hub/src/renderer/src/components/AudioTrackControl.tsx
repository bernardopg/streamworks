import { useState } from 'react'
import { AudioLines } from 'lucide-react'
import { rememberAudio, type AudioMenu } from '@/lib/audioTracks'
import TrackMenu from './TrackMenu'

const ROW = 'flex min-h-10 w-full items-center rounded-lg px-3 text-left text-sm'

/** Faixas de áudio do que está tocando. Some quando só há uma. */
export default function AudioTrackControl({ menu }: { menu: AudioMenu | null }) {
  const [open, setOpen] = useState(false)
  const [reading, setReading] = useState<'idle' | 'busy' | 'failed'>('idle')
  const options = menu?.options
  if (!menu || (options && options.length < 2 && !open)) return null

  const toggle = () => {
    setOpen(!open)
    if (open || options || !menu.load || reading === 'busy') return
    setReading('busy')
    void menu.load().then(found => setReading(found ? 'idle' : 'failed'))
  }
  const choose = (index: number) => {
    if (options) rememberAudio(options[index])
    menu.pick(index)
    setOpen(false)
  }

  return (
    <div className="relative">
      <button
        onClick={toggle}
        aria-label="Faixa de áudio"
        aria-haspopup="menu"
        aria-expanded={open}
        title="Faixa de áudio"
        className="flex h-11 w-11 items-center justify-center rounded-lg text-white hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
      >
        <AudioLines size={20} />
      </button>
      {open && (
        <TrackMenu label="Faixa de áudio" onClose={() => setOpen(false)}>
          {!options || options.length < 2 ? (
            <p role="status" className="px-3 py-2 text-sm text-ink-300">
              {options ? 'Só há uma faixa de áudio.' : reading === 'failed' ? 'A fonte não informou as faixas de áudio.' : 'Procurando faixas de áudio…'}
            </p>
          ) : options.map((option, index) => (
            <button key={option.label} role="menuitemradio" aria-checked={menu.current === index} onClick={() => choose(index)} className={`${ROW} ${menu.current === index ? 'bg-violet-500/20 text-white' : 'text-ink-300 hover:bg-white/5'}`}>
              <span className="truncate">{option.label}</span>
            </button>
          ))}
        </TrackMenu>
      )}
    </div>
  )
}
