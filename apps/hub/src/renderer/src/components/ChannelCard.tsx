import { useEffect, useRef, useState } from 'react'
import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import { useAppContext } from '@/context/AppContext'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import { countryFlag, countryName } from '@/lib/country'

interface Props {
  group: ChannelGroup
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  /** 'row' = largura fixa p/ fileiras horizontais; 'grid' = preenche a célula da grade. */
  layout?: 'row' | 'grid'
}

export default function ChannelCard({ group, onPlay, layout = 'row' }: Props) {
  const { isFavorite, toggleFavorite, nowPlaying, mpvAvailable } = useAppContext()
  const [picker, setPicker] = useState(false)
  const cardRef = useRef<HTMLDivElement>(null)

  const multi = group.variant_count > 1
  // Variante "ativa" do card: a que está tocando (se for deste grupo) ou a primária.
  const playingVariant = group.variants.find(v => v.id === nowPlaying?.id) ?? null
  const active: ChannelVariant = playingVariant ?? group.primary
  const fav = isFavorite(active.id)
  const isNowPlaying = playingVariant != null
  const country = group.country ?? active.catalog?.country
  const flag = countryFlag(country)
  const countryLabel = countryName(country)

  // Fecha o popover ao clicar fora ou apertar Esc.
  useEffect(() => {
    if (!picker) return
    const onDown = (e: MouseEvent) => {
      if (cardRef.current && !cardRef.current.contains(e.target as Node)) setPicker(false)
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); setPicker(false) } }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey, true)
    }
  }, [picker])

  const playVariant = (variant: ChannelVariant, mode: 'inline' | 'mpv' = 'inline') => {
    setPicker(false)
    onPlay(variant, mode, multi ? group.variants : undefined)
  }

  // Clique no card: 1 variante toca direto; várias abrem o seletor.
  const handleActivate = (mode: 'inline' | 'mpv' = 'inline') => {
    if (multi) setPicker(p => !p)
    else playVariant(group.primary, mode)
  }

  const handleFav = (e: React.MouseEvent) => {
    e.stopPropagation()
    toggleFavorite(active)
  }

  const handleMpv = (e: React.MouseEvent) => {
    e.stopPropagation()
    handleActivate('mpv')
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.currentTarget !== e.target) return
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      handleActivate('inline')
    }
  }

  const cardState = isNowPlaying
    ? 'border-emerald-400/60 shadow-emerald hover:-translate-y-1'
    : 'border-white/[0.08] hover:border-violet-400/40 hover:shadow-card-hover hover:-translate-y-1'

  return (
    <div
      ref={cardRef}
      data-card
      role="button"
      tabIndex={0}
      aria-haspopup={multi ? 'menu' : undefined}
      aria-expanded={multi ? picker : undefined}
      aria-label={multi ? `${group.display_name} — ${group.variant_count} fontes` : `Assistir ${group.display_name}`}
      className={`
        group touch-stable-card relative cursor-pointer select-none overflow-hidden rounded-xl
        border bg-[#0B0B17] shadow-card transition-all duration-200 will-change-transform
        focus:outline-none focus:ring-2 focus:ring-violet-500/50 focus:ring-offset-2 focus:ring-offset-bg-base
        ${layout === 'grid' ? 'w-full' : 'w-[var(--card-min)] flex-shrink-0 snap-start sm:w-52'}
        ${picker ? 'z-30' : ''}
        ${cardState}
      `}
      onClick={() => handleActivate('inline')}
      onKeyDown={handleKeyDown}
    >
      <div className="relative aspect-[16/10] min-h-[112px] w-full overflow-hidden bg-gradient-to-br from-bg-elevated via-[#101024] to-black">
        <ChannelLogo channel={active} className="h-full w-full" />
        <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-transparent opacity-90" />
        <div className="absolute inset-0 bg-violet-500/0 transition group-hover:bg-violet-500/10" />

        <div className="absolute left-2 top-2 flex items-center gap-1.5">
          <QualityBadge quality={group.quality} />
          {flag && countryLabel && (
            <span
              className="quality-badge border-white/20 bg-black/35 text-sm leading-none"
              aria-label={countryLabel}
              title={countryLabel}
            >
              {flag}
            </span>
          )}
          {active.catalog?.validation_status === 'ok' && (
            <span className="quality-badge border-sky-400/50 bg-sky-500/20 text-sky-200" title="Validado no snapshot publicado">
              ✓
            </span>
          )}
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
            <span className="ml-0.5 text-lg text-white">{multi ? '⋮' : '▶'}</span>
          </div>
        </div>
      </div>

      <div className="space-y-2 px-3.5 py-3">
        <div className="line-clamp-2 min-h-[38px] text-sm font-black leading-tight tracking-[-0.01em] text-ink-100 transition-colors group-hover:text-white">
          {group.display_name}
        </div>
        <div className="flex items-center justify-between gap-2 text-[11px]">
          <span className="min-w-0 truncate text-ink-500">{group.group || 'Sem grupo'}</span>
          {multi ? (
            <span className="flex-shrink-0 rounded-md border border-violet-400/25 bg-violet-500/15 px-1.5 py-0.5 font-mono text-[10px] text-violet-200">
              {group.variant_count} fontes
            </span>
          ) : (
            active.source && (
              <span className="max-w-[74px] truncate rounded-md border border-white/[0.08] bg-white/[0.035] px-1.5 py-0.5 font-mono text-[10px] text-violet-300">
                {active.source}
              </span>
            )
          )}
        </div>
      </div>

      {/* Barra de ações no hover */}
      <div className="touch-card-actions absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/95 via-black/65 to-transparent px-3 py-2 opacity-0 translate-y-2 transition-all duration-200 group-hover:translate-y-0 group-hover:opacity-100 group-focus-within:translate-y-0 group-focus-within:opacity-100">
        <button
          onClick={(e) => { e.stopPropagation(); handleActivate('inline') }}
          className="min-h-11 rounded-lg bg-violet-500 px-4 py-2 text-xs font-black text-white transition hover:bg-violet-400 focus:outline-none focus:ring-2 focus:ring-violet-300/60"
        >
          {multi ? 'Escolher fonte' : 'Assistir'}
        </button>
        <div className="flex items-center gap-1">
          {mpvAvailable && (
            <button
              onClick={handleMpv}
              title="Abrir no mpv"
              aria-label={`Abrir ${group.display_name} no mpv`}
              className="min-h-11 rounded-lg border border-white/15 px-3 py-2 text-xs font-bold text-ink-300 transition hover:border-emerald-400/40 hover:text-emerald-300 focus:outline-none focus:ring-2 focus:ring-emerald-400/30"
            >
              mpv
            </button>
          )}
          <button
            onClick={(e) => {
              e.stopPropagation()
              navigator.clipboard.writeText(active.url).catch(() => {})
            }}
            title="Copiar URL do stream"
            aria-label={`Copiar URL de ${group.display_name}`}
            className="flex h-11 w-9 items-center justify-center rounded-lg border border-white/10 text-ink-500 transition hover:border-violet-400/30 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
          >
            ⎘
          </button>
        </div>
      </div>

      {/* Popover de seleção de fonte/qualidade */}
      {multi && picker && (
        <div
          role="menu"
          aria-label={`Fontes de ${group.display_name}`}
          className="absolute inset-x-2 bottom-2 top-2 z-40 flex flex-col overflow-hidden rounded-xl border border-violet-400/30 bg-[#0B0B17]/97 shadow-card-hover backdrop-blur-xl animate-fade-in"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="flex items-center justify-between border-b border-white/10 px-3 py-2">
            <span className="truncate text-xs font-black text-white">{group.display_name}</span>
            <button
              onClick={() => setPicker(false)}
              className="ml-2 flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-md text-ink-400 hover:bg-white/10 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40"
              aria-label="Fechar seletor"
            >
              ✕
            </button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
            {group.variants.map(v => {
              const playing = v.id === nowPlaying?.id
              return (
                <button
                  key={v.id}
                  role="menuitem"
                  onClick={() => playVariant(v, 'inline')}
                  className={`mb-1 flex w-full items-center gap-2 rounded-lg border px-2.5 py-2 text-left transition last:mb-0 focus:outline-none focus:ring-2 focus:ring-violet-500/40 ${
                    playing
                      ? 'border-emerald-400/40 bg-emerald-500/10'
                      : 'border-white/[0.06] bg-white/[0.02] hover:border-violet-400/40 hover:bg-violet-500/10'
                  }`}
                >
                  <QualityBadge quality={v.quality} />
                  <span className="min-w-0 flex-1 truncate text-[11px] font-mono text-ink-300">
                    {v.source || 'fonte'}
                  </span>
                  {playing && <span className="text-[10px] font-black text-emerald-300">ON</span>}
                  <span className="text-xs text-violet-300">▶</span>
                </button>
              )
            })}
          </div>
          {mpvAvailable && (
            <div className="border-t border-white/10 p-1.5">
              <button
                onClick={() => playVariant(group.primary, 'mpv')}
                className="w-full rounded-lg border border-white/10 px-2.5 py-2 text-[11px] font-bold text-ink-300 transition hover:border-emerald-400/40 hover:text-emerald-300 focus:outline-none focus:ring-2 focus:ring-emerald-400/30"
              >
                Abrir melhor fonte no mpv
              </button>
            </div>
          )}
        </div>
      )}

      {isNowPlaying && <div className="absolute inset-x-0 bottom-0 h-0.5 bg-emerald-400" />}
    </div>
  )
}
