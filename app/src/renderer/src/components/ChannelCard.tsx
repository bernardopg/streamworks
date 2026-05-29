import type { Channel } from '@/types'
import { useAppContext } from '@/context/AppContext'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'

interface Props {
  channel: Channel
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void
}

export default function ChannelCard({ channel, onPlay }: Props) {
  const { isFavorite, toggleFavorite, nowPlaying, mpvAvailable } = useAppContext()
  const fav = isFavorite(channel.id)
  const isNowPlaying = nowPlaying?.id === channel.id

  const handleFav = (e: React.MouseEvent) => {
    e.stopPropagation()
    toggleFavorite(channel)
  }

  const handleMpv = (e: React.MouseEvent) => {
    e.stopPropagation()
    onPlay(channel, 'mpv')
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    // Avoid triggering playback when interacting with nested buttons.
    if (e.currentTarget !== e.target) return
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      onPlay(channel, 'inline')
    }
  }

  const cardState = isNowPlaying
    ? 'border-emerald-400/60 shadow-emerald hover:-translate-y-1'
    : 'border-white/[0.08] hover:border-violet-400/40 hover:shadow-card-hover hover:-translate-y-1'

  return (
    <div
      role="button"
      tabIndex={0}
      aria-label={`Assistir ${channel.title}`}
      className={`
        group relative w-52 flex-shrink-0 snap-start cursor-pointer select-none overflow-hidden rounded-xl
        border bg-[#0B0B17] shadow-card transition-all duration-200 will-change-transform
        focus:outline-none focus:ring-2 focus:ring-violet-500/50 focus:ring-offset-2 focus:ring-offset-bg-base
        ${cardState}
      `}
      onClick={() => onPlay(channel, 'inline')}
      onKeyDown={handleKeyDown}
    >
      <div className="relative h-32 w-full overflow-hidden bg-gradient-to-br from-bg-elevated to-black">
        <ChannelLogo channel={channel} className="h-full w-full" />
        <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-transparent opacity-90" />
        <div className="absolute inset-0 bg-violet-500/0 transition group-hover:bg-violet-500/10" />

        <div className="absolute left-2 top-2 flex items-center gap-1.5">
          <QualityBadge quality={channel.quality} />
          {isNowPlaying && (
            <span className="quality-badge border-emerald-500/50 bg-emerald-500/20 text-emerald-300">
              ON
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={handleFav}
          aria-pressed={fav ? 'true' : 'false'}
          className={`absolute right-2 top-2 flex h-11 w-11 items-center justify-center rounded-xl border text-base backdrop-blur-md transition-all duration-150 focus:outline-none focus:ring-2 focus:ring-red-400/40 ${
            fav
              ? 'border-red-400/40 bg-red-500/20 text-red-300'
              : 'border-white/10 bg-black/45 text-ink-400 hover:text-white'
          }`}
          title={fav ? 'Remover favorito' : 'Adicionar favorito'}
          aria-label={fav ? 'Remover favorito' : 'Adicionar favorito'}
        >
          {fav ? '♥' : '♡'}
        </button>

        <div className="absolute inset-0 flex items-center justify-center opacity-0 transition-all duration-200 group-hover:opacity-100 group-focus-within:opacity-100">
          <div className="flex h-12 w-12 items-center justify-center rounded-full border border-white/20 bg-white/15 shadow-card backdrop-blur-xl">
            <span className="ml-0.5 text-lg text-white">▶</span>
          </div>
        </div>
      </div>

      <div className="space-y-2 px-3.5 py-3">
        <div className="line-clamp-2 min-h-[38px] text-sm font-black leading-tight tracking-[-0.01em] text-ink-100 transition-colors group-hover:text-white">
          {channel.title}
        </div>
        <div className="flex items-center justify-between gap-2 text-[11px]">
          <span className="min-w-0 truncate text-ink-500">{channel.group || 'Sem grupo'}</span>
          {channel.source && (
            <span className="max-w-[74px] truncate rounded-md border border-white/[0.08] bg-white/[0.035] px-1.5 py-0.5 font-mono text-[10px] text-violet-300">
              {channel.source}
            </span>
          )}
        </div>
      </div>

      <div className="absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/95 via-black/65 to-transparent px-3 py-2 opacity-0 translate-y-2 transition-all duration-200 group-hover:translate-y-0 group-hover:opacity-100 group-focus-within:translate-y-0 group-focus-within:opacity-100">
        <button
          onClick={(e) => { e.stopPropagation(); onPlay(channel, 'inline') }}
          className="min-h-11 rounded-lg bg-violet-500 px-4 py-2 text-xs font-black text-white transition hover:bg-violet-400 focus:outline-none focus:ring-2 focus:ring-violet-300/60"
        >
          Assistir
        </button>
        <div className="flex items-center gap-1">
          {mpvAvailable && (
            <button
              onClick={handleMpv}
              title="Abrir no mpv"
              aria-label={`Abrir ${channel.title} no mpv`}
              className="min-h-11 rounded-lg border border-white/15 px-3 py-2 text-xs font-bold text-ink-300 transition hover:border-emerald-400/40 hover:text-emerald-300 focus:outline-none focus:ring-2 focus:ring-emerald-400/30"
            >
              mpv
            </button>
          )}
          <button
            onClick={(e) => {
              e.stopPropagation()
              navigator.clipboard.writeText(channel.url).catch(() => {})
            }}
            title="Copiar URL do stream"
            aria-label={`Copiar URL de ${channel.title}`}
            className="flex h-11 w-9 items-center justify-center rounded-lg border border-white/10 text-ink-500 transition hover:border-violet-400/30 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
          >
            ⎘
          </button>
        </div>
      </div>

      {isNowPlaying && <div className="absolute inset-x-0 bottom-0 h-0.5 bg-emerald-400" />}
    </div>
  )
}
