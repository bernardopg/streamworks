import type { Channel } from '@/types'

interface Props {
  nowPlaying?: Channel | null
}

export default function TitleBar({ nowPlaying }: Props) {
  return (
    <div className="drag-region flex items-center justify-between h-9 bg-bg-base border-b border-violet-600/10 flex-shrink-0 px-4">
      {/* Left: brand */}
      <div className="no-drag flex items-center gap-2">
        <div className="w-2 h-2 rounded-full bg-violet-500 animate-pulse-violet" />
        <span className="text-xs font-bold text-violet-300 tracking-widest uppercase select-none">
          IPTV Studio
        </span>
      </div>

      {/* Center: now playing */}
      {nowPlaying && (
        <div className="no-drag flex items-center gap-2 max-w-xs">
          <div className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse flex-shrink-0" />
          <span className="text-xs text-ink-400 truncate">
            <span className="text-emerald-400 font-medium">Tocando: </span>
            {nowPlaying.title}
          </span>
        </div>
      )}

      {/* Right: version */}
      <div className="no-drag text-[10px] font-mono text-ink-700 select-none">v1.0</div>
    </div>
  )
}
