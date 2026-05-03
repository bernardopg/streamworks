import { useState, useEffect } from 'react'
import type { Channel } from '@/types'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import { fetchChannels } from '@/api/client'

interface Props {
  channel: Channel
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void
}

export default function Hero({ channel: initial, onPlay }: Props) {
  const [featured, setFeatured] = useState<Channel[]>([initial])
  const [current, setCurrent] = useState(0)

  useEffect(() => {
    fetchChannels({ category: 'destaque', limit: 8 }).then(res => {
      if (res.ok && res.channels.length > 0) {
        setFeatured(res.channels)
        setCurrent(0)
      }
    }).catch(() => {})
  }, [])

  // Auto-cycle every 12s
  useEffect(() => {
    if (featured.length <= 1) return
    const t = setInterval(() => {
      setCurrent(i => (i + 1) % featured.length)
    }, 12000)
    return () => clearInterval(t)
  }, [featured.length])

  const channel = featured[current] ?? initial

  return (
    <div className="relative w-full h-80 md:h-96 overflow-hidden flex-shrink-0">
      {/* Background: logo as blurred bg */}
      <div className="absolute inset-0">
        <div
          className="absolute inset-0 scale-110 blur-2xl opacity-20"
          style={{
            backgroundImage: channel.logo ? `url(${channel.logo})` : undefined,
            backgroundSize: 'cover',
            backgroundPosition: 'center',
          }}
        />
        <div className="absolute inset-0 bg-gradient-to-r from-bg-base via-bg-base/70 to-transparent" />
        <div className="absolute inset-0 bg-gradient-to-t from-bg-base via-transparent to-transparent" />
        {/* Violet glow accent */}
        <div className="absolute bottom-0 left-0 w-96 h-48 bg-violet-glow opacity-30" />
      </div>

      {/* Content */}
      <div className="relative h-full flex items-end px-8 pb-8">
        <div className="flex items-end gap-6">
          {/* Channel logo */}
          <div className="w-24 h-24 md:w-28 md:h-28 rounded-2xl overflow-hidden shadow-card flex-shrink-0
                          border border-violet-600/20 animate-fade-in">
            <ChannelLogo channel={channel} className="w-full h-full" size="lg" />
          </div>

          {/* Info */}
          <div className="pb-1 animate-slide-up">
            <div className="flex items-center gap-2 mb-1.5">
              <QualityBadge quality={channel.quality} />
              {channel.group && (
                <span className="text-xs text-ink-500 font-medium truncate max-w-[160px]">
                  {channel.group}
                </span>
              )}
            </div>

            <h1 className="text-2xl md:text-3xl font-bold text-white mb-1 line-clamp-2 max-w-md">
              {channel.title}
            </h1>

            {channel.source && (
              <div className="text-xs text-ink-500 font-mono mb-4">
                via <span className="text-violet-400">{channel.source}</span>
              </div>
            )}

            <div className="flex items-center gap-3">
              <button
                onClick={() => onPlay(channel, 'inline')}
                className="btn-violet flex items-center gap-2"
              >
                <span>▶</span>
                Assistir
              </button>
              <button
                onClick={() => onPlay(channel, 'mpv')}
                className="btn-ghost flex items-center gap-2"
              >
                <span>⧉</span>
                Abrir mpv
              </button>
            </div>
          </div>
        </div>

        {/* Dot indicators */}
        {featured.length > 1 && (
          <div className="absolute bottom-6 right-8 flex gap-1.5">
            {featured.map((_, i) => (
              <button
                key={i}
                onClick={() => setCurrent(i)}
                className={`h-1 rounded-full transition-all duration-300 ${
                  i === current
                    ? 'w-6 bg-violet-400'
                    : 'w-1.5 bg-ink-600 hover:bg-ink-400'
                }`}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
