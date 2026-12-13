import { Maximize2, Menu, Minus, Search, X } from 'lucide-react'
import { useState } from 'react'
import type { Channel } from '@/types'
import { backendHost } from '@/api/client'
import BrandMark from './BrandMark'

interface Props {
  nowPlaying?: Channel | null
  onSearch?: () => void
  onToggleSidebar?: () => void
}

export default function TitleBar({ nowPlaying, onSearch, onToggleSidebar }: Props) {
  const [maximized, setMaximized] = useState(false)
  const controls = window.electron
  const hasWindowControls = Boolean(controls)

  const toggleMaximize = async () => {
    if (!controls) return
    const state = await controls.windowToggleMaximize()
    setMaximized(state.maximized)
  }

  return (
    <header className="drag-region relative z-20 pt-safe flex h-[calc(var(--titlebar-height)+var(--safe-top))] squat:hidden flex-shrink-0 items-center gap-3 border-b border-white/[0.08] bg-[#0B0B12] px-3 shadow-[0_1px_0_rgba(255,255,255,0.025)]">
      <div className="no-drag flex min-w-0 flex-1 items-center gap-2.5">
        {onToggleSidebar && (
          <button
            onClick={onToggleSidebar}
            className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg border border-white/10 text-ink-300 transition hover:border-violet-400/30 hover:bg-violet-500/10 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40 md:hidden"
            aria-label="Abrir/fechar menu lateral"
          >
            <Menu size={16} aria-hidden="true" />
          </button>
        )}
        <BrandMark className="h-6 w-6 flex-shrink-0 rounded-md" />
        <div className="min-w-0 select-none whitespace-nowrap">
          <span className="text-[11px] font-black uppercase tracking-[0.22em] text-white">StreamWorks</span>
          <span className="ml-2 text-[10px] font-bold uppercase tracking-[0.18em] text-violet-300">Hub</span>
        </div>
      </div>

      <div className="no-drag flex min-w-0 flex-1 justify-center">
        {/* Busca global única do app (a sidebar só repete em telas estreitas).
            Fica disponível também durante a reprodução, ao lado do chip. */}
        <div className="flex min-w-0 items-center gap-2">
          {onSearch && (
            <button
              onClick={onSearch}
              className="hidden h-8 touch:h-11 w-[clamp(160px,24vw,300px)] max-w-full items-center gap-2 rounded-lg border border-white/10 bg-black/20 px-3 text-left text-[11px] text-ink-400 transition hover:border-violet-400/35 hover:bg-violet-500/[0.07] hover:text-ink-200 focus:outline-none focus:ring-2 focus:ring-violet-500/40 md:flex"
              title="Buscar canais (/ ou Ctrl K)"
              aria-label="Buscar canais"
            >
              <Search size={13} className="text-violet-300" aria-hidden="true" />
              <span className="flex-1">Buscar canais</span>
              <kbd className="rounded border border-white/10 bg-white/[0.035] px-1.5 py-0.5 font-mono text-[9px] text-ink-400">/</kbd>
            </button>
          )}
          {nowPlaying && (
            <div className="hidden min-w-0 max-w-[28vw] items-center gap-2 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.08] px-3 py-1.5 desktop:flex">
              <div className="h-1.5 w-1.5 flex-shrink-0 rounded-full bg-emerald-300 animate-pulse" />
              <span className="truncate text-xs text-emerald-100">
                <span className="font-black uppercase tracking-wider text-emerald-300">Ao vivo </span>
                {nowPlaying.title}
              </span>
            </div>
          )}
        </div>
      </div>

      <div className="no-drag flex min-w-0 flex-1 items-center justify-end gap-3">
        <div
          className="hidden max-w-44 items-center gap-1.5 truncate rounded-lg border border-white/[0.08] bg-black/20 px-2.5 py-1 font-mono text-[10px] text-ink-400 desktop:flex"
          title={`Backend local: ${backendHost()}`}
        >
          <span className="h-1.5 w-1.5 flex-shrink-0 rounded-full bg-emerald-400" />
          <span className="truncate">{backendHost()}</span>
        </div>

        {hasWindowControls && controls && (
          <div className="flex items-center gap-2 rounded-full border border-white/[0.08] bg-black/20 px-2 py-1 shadow-inner">
            <button
              type="button"
              onClick={() => void controls.windowMinimize()}
              className="group flex h-5 w-5 items-center justify-center rounded-full bg-amber-400 text-amber-950 transition hover:brightness-110 focus:outline-none focus:ring-2 focus:ring-amber-300/70"
              aria-label="Minimizar janela"
              title="Minimizar"
            >
              <Minus className="h-3 w-3 stroke-[2.5] opacity-70 transition group-hover:opacity-100" />
            </button>
            <button
              type="button"
              onClick={() => void toggleMaximize()}
              className="group flex h-5 w-5 items-center justify-center rounded-full bg-emerald-400 text-emerald-950 transition hover:brightness-110 focus:outline-none focus:ring-2 focus:ring-emerald-300/70"
              aria-label={maximized ? 'Restaurar janela' : 'Maximizar janela'}
              title={maximized ? 'Restaurar' : 'Maximizar'}
            >
              <Maximize2 className={`h-2.5 w-2.5 stroke-[2.5] opacity-70 transition ${maximized ? 'rotate-45' : ''} group-hover:opacity-100`} />
            </button>
            <button
              type="button"
              onClick={() => void controls.windowClose()}
              className="group flex h-5 w-5 items-center justify-center rounded-full bg-red-400 text-red-950 transition hover:brightness-110 focus:outline-none focus:ring-2 focus:ring-red-300/70"
              aria-label="Fechar janela"
              title="Fechar"
            >
              <X className="h-3 w-3 stroke-[2.5] opacity-70 transition group-hover:opacity-100" />
            </button>
          </div>
        )}
      </div>
    </header>
  )
}
