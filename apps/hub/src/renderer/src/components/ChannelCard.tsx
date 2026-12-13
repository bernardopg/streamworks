import { memo, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, Copy, Heart, Layers3, Play, X } from 'lucide-react'
import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import { useAppContext } from '@/context/AppContext'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import { countryCode, countryName } from '@/lib/country'
import { friendlySourceName, sourceLabels, stripFlags } from '@/lib/display'
import { prefetchProbe } from '@/lib/streamProbe'
import { useGuide } from '@/lib/guide'
import { PHONE_QUERY, useMediaQuery } from '@/lib/media'

interface Props {
  group: ChannelGroup
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  /** 'row' largura fixa p/ fileiras horizontais; 'grid' = preenche a célula da grade. */
  layout?: 'row' | 'grid'
  /** Rótulo de grupo redundante na tela atual (ex.: "Esportes" dentro de Esportes). */
  hideGroup?: string
}

/** Hover/foco por este tempo antecipa o probe do stream (abre ~3 s mais rápido). */
const PREFETCH_DELAY_MS = 250

function ChannelCard({ group, onPlay, layout = 'row', hideGroup }: Props) {
  const { isFavorite, toggleFavorite, nowPlaying, mpvAvailable } = useAppContext()
  const [picker, setPicker] = useState(false)
  const cardRef = useRef<HTMLDivElement>(null)
  const sheetRef = useRef<HTMLDivElement>(null)
  // No celular o card tem ~110 pt: o seletor vira folha inferior fora dele.
  const asSheet = useMediaQuery(PHONE_QUERY)
  const prefetchTimer = useRef<number | null>(null)

  const multi = group.variant_count > 1
  // Variante "ativa" do card: que está tocando (se for deste grupo) ou primária.
  const playingVariant = group.variants.find(v => v.id === nowPlaying?.id) ?? null
  const active: ChannelVariant = playingVariant ?? group.primary
  const fav = isFavorite(group)
  const isNowPlaying = playingVariant != null
  const country = group.country ?? active.catalog?.country
  const code = countryCode(country)
  const countryLabel = countryName(country)
  const title = stripFlags(group.display_name)
  const guide = useGuide(active.tvg_id || undefined)
  const groupLabel = group.group && group.group !== hideGroup ? group.group : ''

  // Fecha o popover ao clicar fora ou apertar Esc.
  useEffect(() => {
    if (!picker) return
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node
      if (cardRef.current?.contains(target) || sheetRef.current?.contains(target)) return
      setPicker(false)
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); setPicker(false) } }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey, true)
    }
  }, [picker])

  useEffect(() => () => {
    if (prefetchTimer.current !== null) window.clearTimeout(prefetchTimer.current)
  }, [])

  const schedulePrefetch = () => {
    if (prefetchTimer.current !== null) return
    prefetchTimer.current = window.setTimeout(() => {
      prefetchTimer.current = null
      prefetchProbe(group.primary)
    }, PREFETCH_DELAY_MS)
  }
  const cancelPrefetch = () => {
    if (prefetchTimer.current === null) return
    window.clearTimeout(prefetchTimer.current)
    prefetchTimer.current = null
  }

  // O player mostra o nome do card, não o título de cada fonte.
  const named = (variant: ChannelVariant): ChannelVariant => ({ ...variant, card_name: group.display_name })
  const playVariant = (variant: ChannelVariant, mode: 'inline' | 'mpv' = 'inline') => {
    setPicker(false)
    onPlay(named(variant), mode, multi ? group.variants.map(named) : undefined)
  }

  // Um clique toca a melhor fonte (a primária); trocar de fonte fica no botão
  // "Fontes" e na gaveta do player, que já recebe a lista de variantes.
  const handleActivate = (mode: 'inline' | 'mpv' = 'inline') => playVariant(group.primary, mode)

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
  const labels = multi ? sourceLabels(group.variants) : []

  const sourceMenu = (
    <div
      role="menu"
      aria-label={`Fontes de ${title}`}
      className={`${asSheet ? 'max-h-[75dvh]' : 'absolute inset-x-2 bottom-2 top-2 z-40 rounded-xl'} flex flex-col overflow-hidden border border-violet-400/30 bg-[#0B0B17]/97 shadow-card-hover backdrop-blur-xl animate-fade-in`}
      onClick={(e) => e.stopPropagation()}
    >
      <div className="flex items-center justify-between border-b border-white/10 px-3 py-2">
        <span className="truncate text-xs font-black text-white">{title}</span>
        <button
          onClick={() => setPicker(false)}
          className="ml-2 flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-md text-ink-400 touch:h-11 touch:w-11 hover:bg-white/10 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40"
          aria-label="Fechar seletor"
        >
          <X size={14} aria-hidden="true" />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
        {group.variants.map((v, index) => {
          const playing = v.id === nowPlaying?.id
          return (
            <button
              key={v.id}
              role="menuitem"
              onClick={() => playVariant(v, 'inline')}
              className={`mb-1 flex w-full items-center gap-2 rounded-lg border px-2.5 py-2 text-left transition last:mb-0 touch:min-h-11 focus:outline-none focus:ring-2 focus:ring-violet-500/40 ${
                playing
                  ? 'border-emerald-400/40 bg-emerald-500/10'
                  : 'border-white/[0.06] bg-white/[0.02] hover:border-violet-400/40 hover:bg-violet-500/10'
              }`}
            >
              <QualityBadge quality={v.quality} />
              <span className="min-w-0 flex-1 truncate text-[11px] font-mono text-ink-300">
                {labels[index]}
              </span>
              {playing && <span className="text-[10px] font-black text-emerald-300">ON</span>}
              <Play size={12} className="text-violet-300" fill="currentColor" aria-hidden="true" />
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
  )

  return (
    <div
      ref={cardRef}
      data-card
      role="button"
      tabIndex={0}
      aria-label={multi ? `Assistir ${title} — ${group.variant_count} fontes` : `Assistir ${title}`}
      className={`
        group touch-stable-card relative cursor-pointer select-none overflow-hidden rounded-xl
        border bg-[#0B0B17] shadow-card transition-all duration-200 will-change-transform
        focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-base
        ${layout === 'grid' ? 'w-full' : 'w-[var(--card-min)] flex-shrink-0 snap-start roomy:w-52'}
        ${picker ? 'z-30' : ''}
        ${cardState}
      `}
      onClick={() => handleActivate('inline')}
      onKeyDown={handleKeyDown}
      onMouseEnter={schedulePrefetch}
      onMouseLeave={cancelPrefetch}
      onFocus={schedulePrefetch}
      onBlur={cancelPrefetch}
    >
      <div className="relative aspect-[16/10] w-full overflow-hidden bg-gradient-to-br from-bg-elevated via-[#101024] to-black roomy:min-h-[112px]">
        {/* A faixa de cima fica livre para os selos e o coração. */}
        <ChannelLogo channel={active} className="h-full w-full" padding="px-3 pb-1 pt-7 roomy:px-4 roomy:pb-3 roomy:pt-12" />
        <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-transparent opacity-90" />
        <div className="absolute inset-0 bg-violet-500/0 transition group-hover:bg-violet-500/10" />

        <div className="absolute left-1.5 top-1.5 flex items-center gap-1 roomy:left-2 roomy:top-2 roomy:gap-1.5">
          <QualityBadge quality={group.quality} />
          {code && countryLabel && (
            <span
              className="quality-badge hidden border-white/20 bg-black/35 text-ink-200 roomy:inline-flex"
              aria-label={countryLabel}
              title={countryLabel}
            >
              {code}
            </span>
          )}
          {active.catalog?.validation_status === 'ok' && (
            <span className="quality-badge hidden items-center border-sky-400/50 bg-sky-500/20 text-sky-200 roomy:inline-flex" title="Validado no snapshot publicado" aria-label="Validado no snapshot publicado">
              <Check size={11} strokeWidth={3} aria-hidden="true" />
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
          onClick={e => { e.stopPropagation(); toggleFavorite(group) }}
          aria-pressed={fav ? 'true' : 'false'}
          className={`absolute right-1 top-1 z-10 flex h-7 w-7 items-center justify-center rounded-full border backdrop-blur-md before:absolute before:-inset-2 before:content-[''] roomy:before:hidden transition-all duration-150 focus:outline-none focus:ring-2 focus:ring-red-400/40 roomy:right-2 roomy:top-2 roomy:h-11 roomy:w-11 roomy:rounded-xl ${
            fav
              ? 'border-red-400/40 bg-red-500/20 text-red-300'
              : 'border-white/10 bg-black/45 text-ink-300 hover:text-white'
          }`}
          title={fav ? 'Remover favorito' : 'Adicionar favorito'}
          aria-label={fav ? 'Remover favorito' : 'Adicionar favorito'}
        >
          <Heart size={14} className="roomy:h-[17px] roomy:w-[17px]" fill={fav ? 'currentColor' : 'none'} aria-hidden="true" />
        </button>

        {/* `pointer-events-none`: a camada cobre a capa inteira e vem depois
            do coração; sem isto o toque no coração caía nela e abria o player. */}
        <div data-play-hint className="touch-hide pointer-events-none absolute inset-0 flex items-center justify-center opacity-0 transition-all duration-200 group-hover:opacity-100 group-focus-within:opacity-100">
          <div className="flex h-12 w-12 items-center justify-center rounded-full border border-white/20 bg-white/15 shadow-card backdrop-blur-xl">
            <Play size={20} className="ml-0.5 text-white" fill="currentColor" aria-hidden="true" />
          </div>
        </div>
      </div>

      <div className="space-y-1.5 px-2 py-2 roomy:space-y-2 roomy:px-3.5 roomy:py-3">
        <div className="line-clamp-2 min-h-[30px] text-xs font-black leading-tight tracking-[-0.01em] text-ink-100 transition-colors group-hover:text-white roomy:min-h-[38px] roomy:text-sm">
          {title}
        </div>
        {/* Com mouse, a barra de ações cobre esta linha no hover/foco; o gradiente
            translúcido deixava o chip "N fontes" aparecendo atrás dos botões. */}
        <div className="flex items-center justify-between gap-2 text-[10px] transition-opacity duration-200 group-hover:opacity-0 roomy:text-[11px] [@media(hover:hover)]:group-focus-within:opacity-0">
          {guide?.now ? (
            <span className="min-w-0 truncate text-emerald-200/90" title={`Agora: ${guide.now.title}`}>
              <span className="font-bold text-emerald-300">Agora</span> {guide.now.title}
            </span>
          ) : (
            <span className="hidden min-w-0 truncate text-ink-400 roomy:inline">{groupLabel}</span>
          )}
          {multi ? (
            // Botão: no toque não existe a barra de hover, e era a única forma
            // de escolher outra fonte antes de abrir o player.
            <button
              type="button"
              onClick={(e) => { e.stopPropagation(); setPicker(p => !p) }}
              aria-haspopup="menu"
              aria-expanded={picker}
              aria-label={`${group.variant_count} fontes de ${title}`}
              className="relative ml-auto flex-shrink-0 rounded-md border border-violet-400/25 bg-violet-500/15 px-1.5 py-0.5 font-mono text-[10px] text-violet-200 transition before:absolute before:-inset-3 before:content-[''] [@media(hover:hover)]:roomy:before:hidden hover:border-violet-300/50 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            >
              {group.variant_count}<span className="hidden roomy:inline"> fontes</span>
            </button>
          ) : (
            // O nome interno da fonte ("br-tenorioabs") não diz nada a quem
            // assiste; fica no tooltip e no seletor de fontes do player.
            active.source && (
              <span
                className="ml-auto hidden rounded-md border border-white/[0.08] bg-white/[0.035] px-1.5 py-0.5 font-mono text-[10px] text-ink-400 roomy:inline"
                title={`Fonte: ${friendlySourceName(active.source)}`}
              >
                1 fonte
              </span>
            )
          )}
        </div>
      </div>

      {/* Barra de ações no hover */}
      <div className="touch-card-actions absolute inset-x-0 bottom-0 flex items-center justify-between gap-1 bg-gradient-to-t from-black/95 via-black/65 to-transparent px-2 py-2 opacity-0 translate-y-2 transition-all duration-200 group-hover:translate-y-0 group-hover:opacity-100 group-focus-within:translate-y-0 group-focus-within:opacity-100">
        <button
          onClick={(e) => { e.stopPropagation(); handleActivate('inline') }}
          className="min-h-11 shrink-0 whitespace-nowrap rounded-lg bg-violet-500 px-2.5 py-2 text-xs font-black text-white transition hover:bg-violet-400 focus:outline-none focus:ring-2 focus:ring-violet-300/60"
        >
          Assistir
        </button>
        <div className="flex items-center gap-1">
          {multi && (
            <button
              onClick={(e) => { e.stopPropagation(); setPicker(p => !p) }}
              aria-haspopup="menu"
              aria-expanded={picker}
              title="Escolher fonte"
              aria-label={`Escolher fonte de ${title}`}
              className="flex h-11 w-8 items-center justify-center rounded-lg border border-white/15 text-ink-200 transition hover:border-violet-400/40 hover:text-violet-200 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
            >
              <Layers3 size={15} aria-hidden="true" />
            </button>
          )}
          {mpvAvailable && (
            <button
              onClick={(e) => { e.stopPropagation(); handleActivate('mpv') }}
              title="Abrir no mpv"
              aria-label={`Abrir ${title} no mpv`}
              className="min-h-11 rounded-lg border border-white/15 px-2 py-2 text-xs font-bold text-ink-300 transition hover:border-emerald-400/40 hover:text-emerald-300 focus:outline-none focus:ring-2 focus:ring-emerald-400/30"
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
            aria-label={`Copiar URL de ${title}`}
            className="flex h-11 w-8 items-center justify-center rounded-lg border border-white/10 text-ink-400 transition hover:border-violet-400/30 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
          >
            <Copy size={14} aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Seletor de fonte/qualidade */}
      {multi && picker && (asSheet ? createPortal(
        <div className="fixed inset-0 z-[60] flex items-end bg-black/60 animate-fade-in" onClick={() => setPicker(false)}>
          <div ref={sheetRef} className="pb-safe max-h-[75dvh] w-full overflow-hidden rounded-t-2xl" onClick={(e) => e.stopPropagation()}>
            {sourceMenu}
          </div>
        </div>,
        document.body,
      ) : sourceMenu)}

      {isNowPlaying && <div className="absolute inset-x-0 bottom-0 h-0.5 bg-emerald-400" />}
    </div>
  )
}

// Sem memo, cada poll do backend (10 s) redesenhava todos os cards da grade.
export default memo(ChannelCard)
