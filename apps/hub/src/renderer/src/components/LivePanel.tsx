import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { CalendarClock, ChevronRight, LayoutGrid, Radio, RefreshCw, Trophy, Tv } from 'lucide-react'
import { fetchGuideNow } from '@/api/client'
import type { GuideNowItem, GuideNowResponse, GuideNowSection, GuideProgramme } from '@/api/client'
import type { Category, Channel, ChannelGroup, ChannelVariant } from '@/types'
import { stripFlags } from '@/lib/display'
import { formatClock } from '@/lib/guide'
import { deferEffect } from '@/lib/deferEffect'
import ChannelLogo from './ChannelLogo'
import CountryBadge from './CountryBadge'

/** O guia muda devagar; a página se refaz a cada cinco minutos. */
export const LIVE_REFRESH_MS = 5 * 60_000
/** Guia ainda sendo montado no servidor: tenta de novo em um minuto. */
export const LIVE_RETRY_MS = 60_000
/** Barras de progresso e "começa em" andam a cada meio minuto. */
const CLOCK_TICK_MS = 30_000
/** Canais à mostra por categoria antes de "Mostrar mais". */
export const LIVE_SECTION_PREVIEW = 6

interface Props {
  guide?: boolean
  sportsOnly?: boolean
  backendReady: boolean
  categories: Category[]
  onNavigate: (slug: string) => void
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  /** Canais em tela, na ordem da página: base do zapping do player. */
  onGroupsChange?: (groups: ChannelGroup[]) => void
}

type State =
  | { status: 'loading' }
  | { status: 'error' }
  | { status: 'ready'; data: GuideNowResponse }

function startsIn(start: number, now: number): string {
  const minutes = Math.max(0, Math.round((start - now) / 60))
  if (minutes < 1) return 'agora'
  if (minutes < 60) return `em ${minutes} min`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest ? `em ${hours}h ${String(rest).padStart(2, '0')}` : `em ${hours}h`
}

function progressOf(programme: GuideProgramme, now: number): number {
  const span = programme.stop - programme.start
  if (span <= 0) return 0
  return Math.min(100, Math.max(0, Math.round(((now - programme.start) / span) * 100)))
}

/**
 * Ao vivo: o que está no ar agora, a partir do guia (EPG). Esportes abre a
 * página com as transmissões em curso e as próximas, em ordem de horário;
 * depois vêm as outras categorias. A grade de canais de cada categoria segue
 * a um toque, pelos atalhos do topo e pelo "Ver canais" de cada seção.
 */
export default function LivePanel({ guide, sportsOnly, backendReady, categories, onNavigate, onPlay, onGroupsChange }: Props) {
  const [state, setState] = useState<State>({ status: 'loading' })
  const [now, setNow] = useState(() => Date.now() / 1000)

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const data = await fetchGuideNow(signal)
      if (signal?.aborted) return
      setState({ status: 'ready', data })
      setNow(Date.now() / 1000)
    } catch {
      if (!signal?.aborted) setState(current => (current.status === 'ready' ? current : { status: 'error' }))
    }
  }, [])

  // Guia ainda sem índice: volta a perguntar logo, em vez de esperar 5 min.
  const pending = state.status === 'ready' && !state.data.ready
  useEffect(() => {
    if (!backendReady) return
    const controller = new AbortController()
    const cancel = deferEffect(() => load(controller.signal))
    const timer = window.setInterval(() => void load(controller.signal), pending ? LIVE_RETRY_MS : LIVE_REFRESH_MS)
    const onVisible = () => { if (document.visibilityState === 'visible') void load(controller.signal) }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancel()
      controller.abort()
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [backendReady, load, pending])

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now() / 1000), CLOCK_TICK_MS)
    return () => window.clearInterval(timer)
  }, [])

  const sections = useMemo(() => (state.status === 'ready' ? state.data.sections : []), [state])

  // Programa terminou: busca a lista nova uma vez por término, sem esperar
  // os 5 min. Se o servidor devolver o mesmo programa (guia atrasado), não
  // insiste: o próximo pedido é o do intervalo normal.
  const endedHandled = useRef(0)
  useEffect(() => {
    if (!backendReady || state.status !== 'ready') return
    const ended = lastEnded(state.data.sections, now)
    if (ended <= endedHandled.current) return
    endedHandled.current = ended
    void load()
  }, [backendReady, load, now, state])

  useEffect(() => {
    if (!onGroupsChange) return
    const seen = new Set<string>()
    const groups: ChannelGroup[] = []
    for (const section of sections) {
      for (const item of [...section.live, ...section.upcoming]) {
        if (seen.has(item.group.key)) continue
        seen.add(item.group.key)
        groups.push(item.group)
      }
    }
    onGroupsChange(groups)
  }, [onGroupsChange, sections])

  const play = useCallback((group: ChannelGroup) => {
    // O player mostra o nome do card, não o título de cada fonte.
    const named = (variant: ChannelVariant): ChannelVariant => ({ ...variant, card_name: group.display_name })
    onPlay(named(group.primary), 'inline', group.variant_count > 1 ? group.variants.map(named) : undefined)
  }, [onPlay])

  const shortcuts = categories.filter(category => !category.slug.startsWith('__'))
  const sports = sections.find(section => section.slug === 'esportes')
  const others = sections.filter(section => section.slug !== 'esportes')
  const empty = state.status === 'ready' && sections.length === 0

  if (sportsOnly && !sports) return null
  if (guide && sections.length > 0) return <section className="mx-auto max-w-6xl p-[var(--page-pad)]">
    <h1 className="my-4 text-xl font-bold">Guia de programação</h1>
    <div className="grid grid-cols-[30%_35%_35%] py-2 text-xs uppercase tracking-wide text-ink-400"><span>Canal</span><span>Agora</span><span>A seguir</span></div>
    {sections.map(row => <div key={row.slug}>
      <button onClick={() => onNavigate(row.slug)} className="min-h-11 font-semibold text-violet-200">{row.title} ›</button>
      {[...new Map([...row.live,...row.upcoming].map(item => [item.group.key,item])).values()].map(item => ({ group: item.group, ...airing(item, now) })).map(({group, now, next}) =>
        <button key={group.key} onClick={() => play(group)} className="grid min-h-14 w-full grid-cols-[30%_35%_35%] items-center border-t border-white/10 text-left text-sm hover:bg-white/5">
          <strong className="break-words pr-2">{group.display_name} <CountryBadge country={group.country} /></strong>
          {[now,next].map((item,i) => <span key={i} className="break-words p-1">{item ? <><small className="block text-violet-300">{formatClock(item.start)} – {formatClock(item.stop)}</small>{item.title}</> : '—'}</span>)}
        </button>)}
    </div>)}
  </section>
  return (
    <section className="mx-auto w-full max-w-[1600px] space-y-8 px-[var(--page-pad)] py-5 sm:space-y-10 sm:py-8" aria-label="Ao vivo">
      {!sportsOnly && <header className="space-y-4">
        <div className="flex items-center justify-between gap-3">
          <h1 className="flex min-w-0 items-center gap-2.5 text-xl font-black tracking-tight text-white sm:text-2xl">
            <span className="relative flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl border border-red-400/25 bg-red-500/10 text-red-300">
              <Radio size={18} aria-hidden="true" />
            </span>
            <span className="truncate">{guide ? 'Guia de programação' : 'No ar agora'}</span>
          </h1>
          <span className="flex-shrink-0 font-mono text-xs text-ink-500" aria-label={`Horário atual ${formatClock(now)}`}>
            {formatClock(now)}
          </span>
        </div>

        {shortcuts.length > 0 && (
          <nav aria-label="Canais por categoria" className="-mx-[var(--page-pad)] flex gap-2 overflow-x-auto px-[var(--page-pad)] pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {shortcuts.map(category => (
              <button
                key={category.slug}
                type="button"
                onClick={() => onNavigate(category.slug)}
                className="inline-flex min-h-11 flex-shrink-0 items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-3.5 text-sm font-bold text-ink-300 transition hover:border-violet-300/40 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/50"
              >
                {category.title}
              </button>
            ))}
          </nav>
        )}
      </header>}

      {state.status === 'loading' && <LiveSkeleton />}

      {state.status === 'error' && (
        <Notice
          icon={<Tv size={26} aria-hidden="true" />}
          title="Programação indisponível"
          message="Não foi possível ler o guia agora. Os canais continuam na grade."
          actions={[
            { label: 'Tentar de novo', onClick: () => { setState({ status: 'loading' }); void load() }, icon: <RefreshCw size={15} aria-hidden="true" /> },
            { label: 'Ver canais', onClick: () => onNavigate('destaque'), icon: <LayoutGrid size={15} aria-hidden="true" /> },
          ]}
        />
      )}

      {empty && (
        <Notice
          icon={<CalendarClock size={26} aria-hidden="true" />}
          title={pending ? 'O guia está sendo montado' : 'Sem programação no guia agora'}
          message={pending
            ? 'O servidor ainda está lendo a programação dos canais. Esta página se atualiza sozinha em instantes.'
            : 'Nenhum canal funcionando tem programa no guia neste momento. Os canais continuam na grade.'}
          actions={[{ label: 'Ver canais', onClick: () => onNavigate('destaque'), icon: <LayoutGrid size={15} aria-hidden="true" /> }]}
        />
      )}

      {sports && (
        <section aria-labelledby="live-sports" className="space-y-6">
          <SectionTitle
            id="live-sports"
            icon={<Trophy size={17} aria-hidden="true" />}
            tone="text-amber-300"
            title="Esportes"
            count={sports.total}
            onMore={() => onNavigate('esportes')}
          />
          {sports.live.length > 0 && <NowGrid items={sports.live} now={now} onPlay={play} label="Esportes no ar" />}
          {sports.upcoming.length > 0 && <Upcoming items={sports.upcoming} now={now} onPlay={play} />}
        </section>
      )}

      {!sportsOnly && others.map(section => (
        <CategorySection key={section.slug} section={section} now={now} onPlay={play} onNavigate={onNavigate} />
      ))}
    </section>
  )
}

function CategorySection({ section, now, onPlay, onNavigate }: {
  section: GuideNowSection
  now: number
  onPlay: (group: ChannelGroup) => void
  onNavigate: (slug: string) => void
}) {
  const [open, setOpen] = useState(false)
  const shown = open ? section.live : section.live.slice(0, LIVE_SECTION_PREVIEW)
  const id = `live-${section.slug}`
  return (
    <section aria-labelledby={id} className="space-y-4">
      <SectionTitle id={id} icon={<Tv size={17} aria-hidden="true" />} tone="text-violet-300" title={section.title} count={section.total} onMore={() => onNavigate(section.slug)} />
      <NowGrid items={shown} now={now} onPlay={onPlay} label={`${section.title} no ar`} />
      {section.live.length > LIVE_SECTION_PREVIEW && (
        <button
          type="button"
          onClick={() => setOpen(value => !value)}
          aria-expanded={open}
          className="inline-flex min-h-11 items-center rounded-xl border border-white/10 px-4 text-sm font-bold text-violet-200 transition hover:border-violet-300/40 hover:bg-violet-400/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/50"
        >
          {open ? 'Mostrar menos' : `Mostrar mais (${section.live.length - LIVE_SECTION_PREVIEW})`}
        </button>
      )}
    </section>
  )
}

function SectionTitle({ id, icon, tone, title, count, onMore }: {
  id: string
  icon: React.ReactNode
  tone: string
  title: string
  count: number
  onMore: () => void
}) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-3">
      <h2 id={id} className="flex min-w-0 items-center gap-2 text-base font-black tracking-tight text-white sm:text-lg">
        <span className={`flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] ${tone}`}>{icon}</span>
        <span className="truncate">{title}</span>
        {count > 0 && <span className="font-mono text-xs font-normal text-ink-500" title={`${count} canais com programa no ar`}>{count}</span>}
      </h2>
      <button
        type="button"
        onClick={onMore}
        aria-label={`Ver canais de ${title}`}
        className="inline-flex min-h-11 flex-shrink-0 items-center gap-0.5 rounded-xl px-2 text-xs font-bold text-ink-400 transition hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/50"
      >
        Ver canais <ChevronRight size={15} aria-hidden="true" />
      </button>
    </div>
  )
}

function NowGrid({ items, now, onPlay, label }: {
  items: GuideNowItem[]
  now: number
  onPlay: (group: ChannelGroup) => void
  label: string
}) {
  return (
    <ul aria-label={label} className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 sm:gap-3 desktop:grid-cols-3">
      {items.map(item => (
        <li key={item.group.key} className="min-w-0">
          <NowCard item={item} now={now} onPlay={() => onPlay(item.group)} />
        </li>
      ))}
    </ul>
  )
}

/**
 * O programa que está no ar agora e o seguinte. A lista vem do servidor a
 * cada 5 min: quando o programa acaba nesse intervalo, o cartão passa para o
 * seguinte em vez de mostrar o que já terminou com a barra cheia.
 */
export function airing(item: GuideNowItem, now: number): { now?: GuideProgramme; next?: GuideProgramme } {
  const { now: current, next } = item
  if (current && current.stop <= now && next && next.start <= now && next.stop > now) return { now: next }
  return { now: current, next }
}

/** Fim do programa que terminou por último entre os da página; 0 se nenhum terminou. */
export function lastEnded(sections: GuideNowSection[], now: number): number {
  let last = 0
  for (const section of sections) {
    for (const item of section.live) {
      if (item.now && item.now.stop <= now && item.now.stop > last) last = item.now.stop
    }
  }
  return last
}

function NowCard({ item, now, onPlay }: { item: GuideNowItem; now: number; onPlay: () => void }) {
  const channel = stripFlags(item.group.display_name)
  const { now: programme, next } = airing(item, now)
  if (!programme) return null
  const percent = progressOf(programme, now)
  return (
    <button
      type="button"
      onClick={onPlay}
      aria-label={`Assistir ${channel}: ${programme.title}`}
      className="group flex h-full w-full items-stretch gap-3 rounded-2xl border border-white/[0.08] bg-[#0B0B17] p-3 text-left transition hover:border-violet-400/40 hover:bg-[#101022] focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50"
    >
      <span className="block h-14 w-14 flex-shrink-0 overflow-hidden rounded-xl border border-white/10 bg-bg-elevated">
        <ChannelLogo channel={item.group.primary} className="h-full w-full" size="sm" />
      </span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="flex items-center gap-2 text-[11px] text-ink-400">
          <span className="truncate font-bold uppercase tracking-wide">{channel}</span>
          <CountryBadge country={item.group.country} />
          <span className="ml-auto flex-shrink-0 font-mono text-ink-500">
            {formatClock(programme.start)}–{formatClock(programme.stop)}
          </span>
        </span>
        <span className="mt-0.5 line-clamp-2 text-sm font-black leading-snug text-white">{programme.title}</span>
        <span className="mt-2 block h-1 overflow-hidden rounded-full bg-white/10" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} aria-label={`${percent}% do programa`}>
          <span className="block h-full rounded-full bg-emerald-400" style={{ width: `${percent}%` }} />
        </span>
        {next && (
          <span className="mt-1.5 truncate text-[11px] text-ink-500">
            <span className="font-bold text-ink-400">{formatClock(next.start)}</span> {next.title}
          </span>
        )}
      </span>
    </button>
  )
}

/** Próximos programas de esporte, em ordem de horário. */
function Upcoming({ items, now, onPlay }: {
  items: GuideNowItem[]
  now: number
  onPlay: (group: ChannelGroup) => void
}) {
  const upcoming = items.filter(item => item.next && item.next.start > now)
  if (upcoming.length === 0) return null
  return (
    <div>
      <h3 className="mb-2 flex items-center gap-2 text-[10px] font-black uppercase tracking-[0.2em] text-ink-400">
        <CalendarClock size={13} aria-hidden="true" /> A seguir
      </h3>
      <ol aria-label="Próximos programas de esporte" className="overflow-hidden rounded-2xl border border-white/[0.08] bg-[#0B0B17]">
        {upcoming.map(item => {
          const programme = item.next as GuideProgramme
          const channel = stripFlags(item.group.display_name)
          return (
            <li key={item.group.key} className="border-t border-white/[0.06] first:border-t-0">
              <button
                type="button"
                onClick={() => onPlay(item.group)}
                aria-label={`Abrir ${channel}: ${programme.title} às ${formatClock(programme.start)}`}
                className="flex min-h-14 w-full items-center gap-3 px-3 py-2 text-left transition hover:bg-white/[0.04] focus:outline-none focus-visible:bg-white/[0.06]"
              >
                <span className="w-14 flex-shrink-0 text-center">
                  <span className="block font-mono text-sm font-black text-white">{formatClock(programme.start)}</span>
                  <span className="block text-[10px] text-ink-500">{startsIn(programme.start, now)}</span>
                </span>
                <span className="block h-9 w-9 flex-shrink-0 overflow-hidden rounded-lg border border-white/10 bg-bg-elevated">
                  <ChannelLogo channel={item.group.primary} className="h-full w-full" size="sm" />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-2 text-sm font-bold leading-snug text-white">{programme.title}</span>
                  <span className="block truncate text-[11px] text-ink-400">{channel}</span>
                </span>
                <CountryBadge country={item.group.country} />
                <ChevronRight size={16} className="flex-shrink-0 text-ink-500" aria-hidden="true" />
              </button>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

function Notice({ icon, title, message, actions }: {
  icon: React.ReactNode
  title: string
  message: string
  actions: { label: string; onClick: () => void; icon: React.ReactNode }[]
}) {
  return (
    <div className="mx-auto max-w-lg rounded-3xl border border-white/10 bg-white/[0.03] px-6 py-10 text-center">
      <span className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border border-violet-300/20 bg-violet-400/10 text-violet-200">{icon}</span>
      <h2 className="text-lg font-black text-white">{title}</h2>
      <p className="mx-auto mt-2 max-w-sm text-sm leading-relaxed text-ink-400">{message}</p>
      <div className="mt-6 flex flex-wrap justify-center gap-2">
        {actions.map((action, index) => (
          <button
            key={action.label}
            type="button"
            onClick={action.onClick}
            className={`${index === 0 ? 'btn-violet' : 'btn-ghost'} inline-flex min-h-11 items-center gap-2 text-sm`}
          >
            {action.icon} {action.label}
          </button>
        ))}
      </div>
    </div>
  )
}

function LiveSkeleton() {
  return (
    <div className="grid gap-2.5 sm:grid-cols-2 sm:gap-3 desktop:grid-cols-3" aria-hidden="true" data-live-skeleton>
      {[1, 2, 3, 4, 5, 6].map(item => <div key={item} className="skeleton h-24 rounded-2xl" />)}
    </div>
  )
}
