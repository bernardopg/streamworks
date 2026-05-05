import type { Channel } from '@/types'

interface Props {
  nowPlaying?: Channel | null
}

export default function TitleBar({ nowPlaying }: Props) {
  return (
    <div className="drag-region flex h-10 flex-shrink-0 items-center justify-between border-b border-white/10 bg-[#050508]/95 px-4 backdrop-blur-xl">
      <div className="no-drag flex items-center gap-3">
        <div className="relative flex h-5 w-5 items-center justify-center rounded-md border border-violet-400/25 bg-violet-400/10">
          <div className="h-1.5 w-1.5 rounded-full bg-violet-300 shadow-violet-sm" />
        </div>
        <div className="select-none">
          <span className="text-[11px] font-black uppercase tracking-[0.28em] text-white">IPTV</span>
          <span className="ml-2 text-[11px] font-semibold uppercase tracking-[0.22em] text-violet-300">Studio</span>
        </div>
      </div>

      {nowPlaying && (
        <div className="no-drag hidden max-w-sm items-center gap-2 rounded-full border border-emerald-400/15 bg-emerald-400/10 px-3 py-1 md:flex">
          <div className="h-1.5 w-1.5 flex-shrink-0 rounded-full bg-emerald-300 animate-pulse" />
          <span className="truncate text-xs text-emerald-100">
            <span className="font-black uppercase tracking-wider text-emerald-300">Ao vivo </span>
            {nowPlaying.title}
          </span>
        </div>
      )}

      <div className="no-drag select-none rounded-full border border-white/10 px-2.5 py-1 font-mono text-[10px] text-ink-600">local</div>
    </div>
  )
}
