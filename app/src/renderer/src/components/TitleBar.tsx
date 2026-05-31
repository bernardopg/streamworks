import type { Channel } from '@/types'

interface Props {
  nowPlaying?: Channel | null
  onSearch?: () => void
  onToggleSidebar?: () => void
}

export default function TitleBar({ nowPlaying, onSearch, onToggleSidebar }: Props) {
  return (
    <div className="drag-region flex h-10 flex-shrink-0 items-center justify-between border-b border-white/10 bg-[#050508]/95 px-4 backdrop-blur-xl">
      <div className="no-drag flex items-center gap-3">
        {onToggleSidebar && (
          <button
            onClick={onToggleSidebar}
            className="flex h-7 w-7 items-center justify-center rounded-lg border border-white/10 text-ink-300 transition hover:border-violet-400/30 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40 lg:hidden"
            aria-label="Abrir/fechar menu lateral"
          >
            ☰
          </button>
        )}
        <div className="relative flex h-5 w-5 items-center justify-center rounded-md border border-violet-400/25 bg-violet-400/10">
          <div className="h-1.5 w-1.5 rounded-full bg-violet-300 shadow-violet-sm" />
        </div>
        <div className="select-none">
          <span className="text-[11px] font-black uppercase tracking-[0.28em] text-white">IPTV</span>
          <span className="ml-2 text-[11px] font-semibold uppercase tracking-[0.22em] text-violet-300">Studio</span>
        </div>
      </div>

      {nowPlaying ? (
        <div className="no-drag hidden max-w-sm items-center gap-2 rounded-full border border-emerald-400/15 bg-emerald-400/10 px-3 py-1 md:flex">
          <div className="h-1.5 w-1.5 flex-shrink-0 rounded-full bg-emerald-300 animate-pulse" />
          <span className="truncate text-xs text-emerald-100">
            <span className="font-black uppercase tracking-wider text-emerald-300">Ao vivo </span>
            {nowPlaying.title}
          </span>
        </div>
      ) : onSearch ? (
        <button
          onClick={onSearch}
          className="no-drag hidden items-center gap-2 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-[10px] text-ink-500 transition hover:border-violet-400/25 hover:text-ink-300 md:flex focus:outline-none focus:ring-1 focus:ring-violet-500/40"
          title="Buscar canais (/ ou Ctrl K)"
        >
          <span className="text-violet-300">⌕</span>
          Buscar canais
          <kbd className="rounded border border-white/10 bg-white/[0.03] px-1 font-mono text-[9px] text-ink-700">/</kbd>
        </button>
      ) : null}

      <div className="no-drag flex items-center gap-2">
        <div className="select-none rounded-full border border-white/10 px-2.5 py-1 font-mono text-[10px] text-ink-600">
          127.0.0.1:8472
        </div>
      </div>
    </div>
  )
}
