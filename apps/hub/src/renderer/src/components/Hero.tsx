import { Copy, Play } from 'lucide-react'
import { useState, useEffect } from 'react'
import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import CountryBadge from './CountryBadge'
import { fetchChannelGroups } from '@/api/client'
import { channelToGroup } from '@/lib/groups'
import { useAppContext } from '@/context/AppContext'
import { friendlySourceName } from '@/lib/display'

interface Props {
  channel: Channel
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
}

export default function Hero({ channel: initial, onPlay }: Props) {
  const [featured, setFeatured] = useState<ChannelGroup[]>([channelToGroup(initial)])
  const [current, setCurrent] = useState(0)
  const { mpvAvailable } = useAppContext()

  useEffect(() => {
    fetchChannelGroups({ category: 'destaque', limit: 8 }).then(res => {
      if (res.ok && res.groups.length > 0) {
        setFeatured(res.groups)
        setCurrent(0)
      }
    }).catch(() => {})
  }, [])

  useEffect(() => {
    if (featured.length <= 1) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const t = setInterval(() => setCurrent(i => (i + 1) % featured.length), 12000)
    return () => clearInterval(t)
  }, [featured.length])

  const group = featured[current] ?? channelToGroup(initial)
  const channel = group.primary
  const play = (mode: 'inline' | 'mpv') =>
    onPlay(channel, mode, group.variant_count > 1 ? group.variants : undefined)

  return (
    <section className="relative min-h-[var(--hero-min)] overflow-hidden border-b border-white/5 bg-[#07070D]" aria-label="Canal em destaque">
      <div className="absolute inset-0">
        <div className="absolute inset-0 bg-[linear-gradient(115deg,rgba(7,7,13,0.98)_0%,rgba(7,7,13,0.88)_48%,rgba(19,19,40,0.54)_100%)]" />
        <div className="absolute inset-x-7 top-6 h-px bg-gradient-to-r from-violet-300/0 via-violet-300/50 to-violet-300/0" />
        <div className="absolute inset-x-0 bottom-0 h-32 bg-gradient-to-t from-bg-base to-transparent" />
      </div>

      <div className="relative grid min-h-[var(--hero-min)] grid-cols-1 gap-5 px-[var(--page-pad)] pb-7 pt-6 sm:pb-8 md:grid-cols-[minmax(0,1fr)_220px] md:items-end desktop:grid-cols-[minmax(0,1fr)_300px] desktop:pb-10 desktop:pt-8">
        <div className="max-w-3xl animate-slide-up">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.035] px-3 py-1.5 text-[10px] font-black uppercase tracking-[0.18em] text-ink-400 sm:tracking-[0.24em]">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            Destaque operacional · pronto para teste
          </div>

          <div className="mb-3 flex flex-wrap items-center gap-2">
            <QualityBadge quality={channel.quality} />
            <CountryBadge country={group.country} />
            {channel.group && (
              <span className="rounded-md border border-white/10 bg-black/20 px-2 py-1 text-xs font-semibold text-ink-300">
                {channel.group}
              </span>
            )}
            {channel.source && (
              <span className="rounded-md border border-violet-400/15 bg-violet-400/10 px-2 py-1 font-mono text-xs text-violet-200" title={channel.source}>
                {friendlySourceName(channel.source)}
              </span>
            )}
          </div>

          <h1 className="mb-3 max-w-2xl text-[clamp(1.85rem,5vw,4rem)] font-black leading-[0.98] text-white sm:mb-4">
            {group.display_name}
          </h1>

          <p className="mb-5 max-w-xl text-sm leading-relaxed text-ink-400 sm:mb-6">
            Primeiro teste no player interno. Se o stream cair, confirme no mpv antes de descartar a fonte.
          </p>

          <div className="flex flex-wrap items-center gap-3">
            <button
              onClick={() => play('inline')}
              className="btn-violet inline-flex items-center gap-2 text-sm"
            >
              <Play size={14} fill="currentColor" aria-hidden="true" />
              Assistir agora
            </button>
            {mpvAvailable && (
              <button
                onClick={() => play('mpv')}
                className="btn-ghost inline-flex items-center gap-2 text-sm"
              >
                <span>⧉</span>
                Abrir no mpv
              </button>
            )}
            <button
              onClick={() => {
                navigator.clipboard.writeText(channel.url).catch(() => {})
              }}
              className="btn-ghost inline-flex items-center gap-2 text-sm"
              title="Copiar URL do stream"
            >
              <Copy size={15} aria-hidden="true" />
              <span className="hidden xs:inline">Copiar URL</span>
            </button>
          </div>
        </div>

        <div className="hidden w-[220px] flex-col items-center justify-self-end md:flex desktop:w-[300px]">
          <div className="relative h-44 w-44 overflow-hidden rounded-2xl border border-white/10 bg-bg-elevated shadow-card desktop:h-60 desktop:w-60">
            <ChannelLogo channel={channel} className="h-full w-full" size="lg" />
            <div className="absolute inset-0 rounded-2xl ring-1 ring-inset ring-white/10" />
          </div>
          {featured.length > 1 && (
            <div className="mt-4 flex w-full justify-center gap-0.5 desktop:gap-1.5">
              {featured.map((_, i) => (
                <button
                  key={i}
                  onClick={() => setCurrent(i)}
                  aria-label={`Selecionar destaque ${i + 1}`}
                  className={`flex h-8 items-center justify-center rounded-full px-1 transition-all duration-300 ${
                    i === current ? 'w-8 bg-violet-300/15 desktop:w-9' : 'w-6 hover:bg-white/10 desktop:w-7'
                  }`}
                >
                  <span className={`h-1.5 rounded-full ${i === current ? 'w-6 bg-violet-300 desktop:w-7' : 'w-1.5 bg-white/25'}`} />
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </section>
  )
}
