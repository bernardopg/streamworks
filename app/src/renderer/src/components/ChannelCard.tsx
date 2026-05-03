import { useState } from 'react'
import type { Channel } from '@/types'
import { useAppContext } from '@/context/AppContext'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'

interface Props {
  channel: Channel
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void
}

export default function ChannelCard({ channel, onPlay }: Props) {
  const [hovered, setHovered] = useState(false)
  const { isFavorite, toggleFavorite, nowPlaying } = useAppContext()
  const fav = isFavorite(channel.id)
  const isNowPlaying = nowPlaying?.id === channel.id

  const handleFav = (e: React.MouseEvent) => {
    e.stopPropagation()
    toggleFavorite(channel)
  }

  const handleMpv = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (window.electron) {
      window.electron.mpvPlay(channel.url, channel.title)
    } else {
      onPlay(channel, 'mpv')
    }
  }

  return (
    <div
      className={`
        relative flex-shrink-0 w-44 rounded-xl overflow-hidden cursor-pointer
        bg-bg-card border transition-all duration-200 group select-none
        ${isNowPlaying
          ? 'border-emerald-500/60 shadow-emerald'
          : hovered
            ? 'border-violet-500/50 shadow-card-hover scale-[1.04] -translate-y-1.5'
            : 'border-transparent shadow-card'
        }
      `}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onClick={() => onPlay(channel, 'inline')}
    >
      {/* Logo area */}
      <div className="relative h-28 w-full bg-bg-elevated overflow-hidden">
        <ChannelLogo channel={channel} className="w-full h-full" />

        {/* Dark overlay on hover */}
        <div
          className={`absolute inset-0 bg-bg-base transition-opacity duration-200
            ${hovered ? 'opacity-55' : 'opacity-0'}`}
        />

        {/* Play button */}
        <div
          className={`absolute inset-0 flex items-center justify-center transition-all duration-200
            ${hovered ? 'opacity-100 scale-100' : 'opacity-0 scale-75'}`}
        >
          <div className="w-11 h-11 rounded-full bg-violet-600/90 flex items-center justify-center
                          shadow-violet border border-violet-400/30">
            <span className="text-white text-base ml-0.5">▶</span>
          </div>
        </div>

        {/* Badges row */}
        <div className="absolute top-2 left-2 flex items-center gap-1">
          <QualityBadge quality={channel.quality} />
          {isNowPlaying && (
            <span className="quality-badge bg-emerald-500/20 border-emerald-500/50 text-emerald-300">
              ▶
            </span>
          )}
        </div>

        {/* Favorite button */}
        <button
          onClick={handleFav}
          className={`absolute top-2 right-2 w-6 h-6 rounded-md flex items-center justify-center
                      transition-all duration-150 text-sm
                      ${fav
                        ? 'text-red-400 bg-red-500/20 border border-red-500/40'
                        : 'text-ink-500 bg-bg-glass border border-ink-700/40 opacity-0 group-hover:opacity-100'
                      }`}
          title={fav ? 'Remover favorito' : 'Adicionar favorito'}
        >
          {fav ? '♥' : '♡'}
        </button>
      </div>

      {/* Info */}
      <div className="px-3 py-2.5">
        <div className="text-sm font-semibold text-ink-100 truncate mb-0.5 group-hover:text-white transition-colors leading-snug">
          {channel.title}
        </div>
        {channel.group && (
          <div className="text-[11px] text-ink-500 truncate">{channel.group}</div>
        )}
      </div>

      {/* Hover action bar */}
      <div
        className={`absolute bottom-0 inset-x-0 flex items-center justify-between px-2.5 py-1.5
                    bg-gradient-to-t from-bg-base to-transparent transition-all duration-200
                    ${hovered ? 'opacity-100' : 'opacity-0'}`}
      >
        <span className="text-[10px] text-violet-400 font-mono truncate max-w-[72px]">
          {channel.source}
        </span>
        <button
          onClick={handleMpv}
          title="Abrir no mpv"
          className="text-ink-400 hover:text-emerald-400 transition-colors text-sm leading-none"
        >
          ⧉
        </button>
      </div>

      {/* Now playing bottom glow */}
      {isNowPlaying && (
        <div className="absolute inset-x-0 bottom-0 h-0.5 bg-emerald-500" />
      )}
    </div>
  )
}
