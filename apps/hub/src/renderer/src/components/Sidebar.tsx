import { Fragment, useEffect, useState } from 'react'
import type { Category, Channel } from '@/types'
import { fetchAddons } from '@/api/client'
import { useAppContext } from '@/context/AppContext'
import { livePlaylists } from '@/lib/livePlaylists'
import { defaults, groups, destinations, pages } from '@/lib/workspace'
import { PanelLeft, Bookmark, CalendarDays, Puzzle, Search, PlayCircle, Shield } from 'lucide-react'
import ChannelLogo from './ChannelLogo'
import { SIDEBAR_BRAND_STEP, visibleBrands } from '@/lib/brandList'

import {
  BadgeCheck, Baby, BarChart3, Bug, ChevronRight, Church, CircleUserRound,
  Clapperboard, Clock3, Film, Globe2, Heart, Home, Languages, Layers3, ListMusic, ListVideo,
  Music2, Newspaper, Radio, RadioTower, Settings, Sparkles, Trophy, Wrench, X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

// `kind: 'sport'` marca modalidades (NBA, Lutas...) que o backend lista antes
// das emissoras; o filtro usa o mesmo parâmetro `brand`.
export interface BrandEntry { brand: string; count: number; kind?: 'sport' | 'brand' }

const CATEGORY_ICONS: Record<string, LucideIcon> = {
  __guide__: CalendarDays, __addons__: Puzzle, __list__: Bookmark, __resume__: PlayCircle, __search__: Search, __admin__: Shield, radio: Radio,
  __hub__: Home,
  __operations__: Wrench,
  __stats__: BarChart3,
  __cinema__: Film,
  __playlists__: ListMusic,
  __live__: RadioTower,
  __favorites__: Heart,
  __history__: Clock3,
  destaque: Sparkles,
  esportes: Trophy,
  noticias: Newspaper,
  'filmes-series': Clapperboard,
  infantil: Baby,
  musica: Music2,
  religiosos: Church,
  latam: Languages,
  portugues: Radio,
  internacional: Globe2,
  oficiais: BadgeCheck,
  todos: ListVideo,
  __debug__: Bug,
  __settings__: Settings,
  __profile__: CircleUserRound,
}

// Itens do grupo "Sistema" — seções dedicadas (não-categorias) renderizadas no
// painel central via slugs virtuais, igual a __favorites__/__history__.
export const SYSTEM_ITEMS: { slug: string; title: string }[] = [
  { slug: '__debug__', title: 'Debug' },
  { slug: '__settings__', title: 'Configurações' },
  { slug: '__profile__', title: 'Perfil' },
]
export const HUB_SLUG = '__hub__'
export const OPERATIONS_SLUG = '__operations__'
/** Abre Operações direto em Estatísticas (`#/operations/stats`). */
export const STATS_SLUG = '__stats__'
export const CINEMA_SLUG = '__cinema__'
export const LIVE_SLUG = '__live__'
export const PLAYLISTS_SLUG = '__playlists__'
export const SYSTEM_SLUGS = [HUB_SLUG, OPERATIONS_SLUG, PLAYLISTS_SLUG, ...SYSTEM_ITEMS.map(i => i.slug)]

interface Props {
  categories: Category[]
  activeCategory: string
  activeBrand?: string | null
  brandsByCategory?: Record<string, BrandEntry[]>
  onSelectCategory: (slug: string) => void
  onSelectBrand?: (slug: string, brand: string) => void
  onExpandCategory?: (slug: string) => void
  onClearHistory?: () => void
  nowPlaying: Channel | null
}

function compactCount(count: number): string {
  if (count > 9999) return `${Math.round(count / 1000)}k`
  if (count > 999) return `${(count / 1000).toFixed(1)}k`
  return String(count)
}

export default function Sidebar({
  categories, activeCategory, activeBrand, brandsByCategory = {},
  onSelectCategory, onSelectBrand, onExpandCategory, onClearHistory, nowPlaying,
}: Props) {
  const { workspace, continueWatching } = useAppContext()
  const [compact, setCompact] = useState(() => localStorage.getItem('sw.compact') === '1')
  const [addons, setAddons] = useState(0)
  const editingSources = activeCategory === '__addons__' || activeCategory === '__settings__'
  useEffect(() => {
    const controller = new AbortController()
    void fetchAddons(controller.signal).then(r => {
      if (!controller.signal.aborted) setAddons(r.addons.filter(a => a.enabled).length)
    }).catch(() => {})
    return () => controller.abort()
  }, [editingSources])
  const [folded, setFolded] = useState<string[]>([])
  const order = workspace?.order ?? destinations
  const counts: Record<string, number> = {
    __playlists__: livePlaylists().length, __addons__: addons, __resume__: continueWatching.length, __list__: workspace?.saved?.length ?? 0,
  }
  const tabs = workspace?.tabs ?? defaults
  const group = (label: string) => {
    const ids = groups[label]
    const members = order.filter(id => ids.includes(id) && !workspace?.hidden?.includes(id))
    if (!members.length) return null
    const closed = folded.includes(label)
    return <nav aria-label={label} className={members.every(id => tabs.includes(id)) ? "hidden md:block mb-2" : "mb-2"}>
      <button className="flex min-h-10 w-full items-center justify-between px-3 text-[11px] font-semibold uppercase tracking-widest text-ink-400 md:hidden desktop:flex"
        aria-expanded={!closed} onClick={() => setFolded(closed ? folded.filter(k => k !== label) : [...folded,label])}>
        {label}<ChevronRight size={14} className={closed ? '' : 'rotate-90'} />
      </button>
      <div className={`${closed ? 'max-md:hidden desktop:hidden' : ''} ${label !== 'Principal' ? 'max-md:grid max-md:grid-cols-2 max-md:gap-1' : ''}`}>
        {members.map(id => {
          const cat = categories.find(c => c.slug === id)
          if (cat && !id.startsWith('__')) return <div key={id} className={tabs.includes(id) ? 'hidden md:block' : ''}>{categoryItem(cat)}</div>
          return <div key={id} className={tabs.includes(id) ? "hidden md:flex items-center" : "flex items-center"}>
            <SidebarItem slug={id} title={pages[id]} count={counts[id] ?? cat?.count ?? 0} active={activeCategory === id} onClick={() => onSelectCategory(id)} />
            {id === '__history__' && hasHistory && onClearHistory && <button onClick={onClearHistory} className="grid size-11 shrink-0 place-items-center text-ink-400 md:hidden desktop:grid" aria-label="Limpar histórico de reprodução"><X size={16}/></button>}
          </div>
        })}
      </div>
    </nav>
  }
  const hasHistory = categories.some(c => c.slug === '__history__')
  const regularCats = categories.filter(c => !c.slug.startsWith('__'))
  const [expanded, setExpanded] = useState<string | null>(activeCategory)

  // Mantém a categoria ativa expandida quando trocada por fora (ex: busca, hero).
  // Ajuste durante o render quando a categoria ativa muda (estado derivado).
  const [previousActive, setPreviousActive] = useState(activeCategory)
  if (previousActive !== activeCategory) {
    setPreviousActive(activeCategory)
    if (!activeCategory.startsWith('__')) setExpanded(activeCategory)
  }

  const categoryItem = (cat: Category) => (
            <CategoryNavItem
              key={cat.slug}
              category={cat}
              active={activeCategory === cat.slug}
              expanded={expanded === cat.slug}
              brands={brandsByCategory[cat.slug] ?? []}
              activeBrand={activeCategory === cat.slug ? activeBrand ?? null : null}
              onSelect={() => { onSelectCategory(cat.slug); setExpanded(cat.slug) }}
              onToggle={() => {
                const opening = expanded !== cat.slug
                setExpanded(opening ? cat.slug : null)
                if (opening) onExpandCategory?.(cat.slug)
              }}
              onSelectBrand={brand => onSelectBrand?.(cat.slug, brand)}
            />
  )
  const extra = regularCats.filter(cat => !destinations.some(id => id === cat.slug))
  const pinned = extra.filter(cat => workspace?.pins?.includes(cat.slug))
  return (
    <aside data-compact={compact} className="sw-nav flex h-full w-full shrink-0 flex-col border-r border-white/10 bg-[#0c0c14] transition-[width] md:w-20 desktop:w-64" aria-label="Navegação da biblioteca">
      <div className="hidden min-h-12 items-center justify-between px-4 desktop:flex">
        <div className="flex items-center gap-2 font-bold md:hidden desktop:flex">Navegação</div>
        <button className="hidden size-11 place-items-center rounded-xl hover:bg-white/5 desktop:grid" aria-label={compact?'Expandir menu':'Recolher menu'} onClick={() => {
          localStorage.setItem('sw.compact', compact ? '0':'1')
          setCompact(!compact)
        }}><PanelLeft size={19}/></button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden px-3 md:px-2 desktop:px-3 [scrollbar-width:thin]">
        {group('Principal')}
        {pinned.map(categoryItem)}
        {group('Explorar')}
        <details className="mb-3" open={!activeCategory.startsWith('__') && !['esportes','radio','infantil'].includes(activeCategory)}>
          <summary className="cursor-pointer rounded-lg px-2 py-3 text-sm text-ink-300 hover:bg-white/5" title="Categorias"><span className="md:hidden desktop:inline">Categorias de TV</span><Layers3 className="hidden md:inline desktop:hidden" size={18}/></summary>
          {extra.filter(cat => !pinned.includes(cat)).map(categoryItem)}
        </details>
        {group('Biblioteca')}
        {group('Fontes')}
        <SidebarItem slug="__admin__" title="Administração" count={0} active={['__admin__','__debug__','__operations__'].includes(activeCategory)} onClick={() => onSelectCategory('__admin__')} />
      </div>
      <div className="grid grid-cols-2 md:block border-t border-white/10 px-3 py-2 md:px-2 desktop:px-3">
        {SYSTEM_ITEMS.slice(1).map(item => <SidebarItem key={item.slug} slug={item.slug} title={item.title} count={0} active={activeCategory === item.slug} onClick={() => onSelectCategory(item.slug)} />)}
      </div>
      {nowPlaying ? (
        <div className="flex-shrink-0 border-t border-white/10 p-3 md:p-2 desktop:p-3">
          <div className="rounded-2xl border border-emerald-400/20 bg-emerald-400/10 p-2.5 md:p-1.5 desktop:p-2.5">
            <div className="mb-2 flex items-center gap-1.5 text-[10px] font-black uppercase tracking-[0.18em] text-emerald-300 md:hidden desktop:flex">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-300 animate-pulse" />
              Ao vivo
            </div>
            <div className="flex items-center gap-2.5 md:justify-center desktop:justify-start">
              <div className="relative h-10 w-10 flex-shrink-0 overflow-hidden rounded-xl border border-emerald-400/20">
                <ChannelLogo channel={nowPlaying} className="h-full w-full" size="sm" />
                <span className="absolute right-0.5 top-0.5 h-2 w-2 rounded-full bg-emerald-300 ring-2 ring-emerald-950 animate-pulse md:block desktop:hidden" />
              </div>
              <div className="min-w-0 flex-1 text-xs font-bold leading-snug text-white line-clamp-2 md:hidden desktop:block">{nowPlaying.title}</div>
            </div>
          </div>
        </div>
      ) : null}
    </aside>
  )
}

interface SidebarItemProps {
  slug: string
  title: string
  count: number
  active: boolean
  onClick: () => void
}

interface CategoryNavItemProps {
  category: Category
  active: boolean
  expanded: boolean
  brands: BrandEntry[]
  activeBrand: string | null
  onSelect: () => void
  onToggle: () => void
  onSelectBrand: (brand: string) => void
}

function CategoryNavItem({
  category, active, expanded, brands, activeBrand, onSelect, onToggle, onSelectBrand,
}: CategoryNavItemProps) {
  const Icon = CATEGORY_ICONS[category.slug] ?? Layers3
  const canExpand = brands.length > 0
  const open = expanded && canExpand
  const [limit, setLimit] = useState(SIDEBAR_BRAND_STEP)
  const { items: shown, hidden } = visibleBrands(brands, limit, activeBrand)

  return (
    <div>
      <div className={`group flex min-h-11 min-w-0 w-full items-center gap-2 rounded-xl border pl-3 pr-1.5 transition md:justify-center md:pl-0 md:pr-0 desktop:justify-start desktop:pl-3 desktop:pr-1.5 ${
        active
          ? 'border-violet-400/25 bg-violet-400/[0.14] text-white shadow-violet-sm'
          : 'border-transparent text-ink-400 hover:border-white/10 hover:bg-white/[0.035] hover:text-ink-200'
      }`}>
        <button
          onClick={onSelect}
          aria-current={active ? 'page' : undefined}
          title={category.title}
          className="flex min-h-11 min-w-0 flex-1 items-center gap-3 py-2.5 text-sm font-semibold focus:outline-none md:justify-center desktop:justify-start"
        >
          <span className={`flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-lg text-[10px] font-black ${
            active ? 'border-violet-300/30 bg-violet-300/15 text-violet-100' : 'border-white/10 bg-black/20 text-ink-500 group-hover:text-violet-300'
          }`}>
            <Icon size={19} strokeWidth={1.8} aria-hidden="true" />
          </span>
          <span className="min-w-0 flex-1 truncate text-left md:hidden desktop:inline">{category.title}</span>
          {category.count > 0 && (
            <span className={`flex-shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] md:hidden desktop:inline ${
              active ? 'bg-black/25 text-violet-100' : 'bg-white/[0.035] text-ink-500 group-hover:text-ink-500'
            }`}>
              <span title={`${category.count} canais`} aria-label={`${category.count} canais`}>{compactCount(category.count)}</span>
            </span>
          )}
        </button>
        {canExpand && (
          <button
            onClick={onToggle}
            aria-label={open ? `Recolher ${category.title}` : `Expandir ${category.title}`}
            aria-expanded={open}
            className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-lg text-ink-500 transition hover:bg-white/10 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/35 md:hidden desktop:flex"
          >
            <ChevronRight size={14} className={`transition-transform duration-200 ${open ? 'rotate-90' : ''}`} aria-hidden="true" />
          </button>
        )}
      </div>

      {open && (
        <div className="mb-1 ml-5 mt-1 space-y-0.5 border-l border-white/10 pl-2 animate-fade-in md:hidden desktop:block">
          {shown.map((b, index) => {
            const on = activeBrand === b.brand
            const hasSports = shown.some(entry => entry.kind === 'sport')
            const heading = hasSports && (index === 0 || shown[index - 1].kind !== b.kind)
              ? (b.kind === 'sport' ? 'Modalidades' : 'Emissoras')
              : null
            return (
              <Fragment key={`${b.kind ?? 'brand'}:${b.brand}`}>
              {heading && (
                <p className="px-2.5 pb-0.5 pt-2 text-[10px] font-semibold uppercase tracking-wider text-ink-500">
                  {heading}
                </p>
              )}
              <button
                onClick={() => onSelectBrand(b.brand)}
                aria-pressed={on}
                className={`flex min-h-9 w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium transition focus:outline-none focus:ring-2 focus:ring-violet-500/30 ${
                  on
                    ? 'bg-violet-500/20 text-violet-100'
                    : 'text-ink-500 hover:bg-white/[0.04] hover:text-ink-200'
                }`}
              >
                <span className="min-w-0 flex-1 truncate text-left">{b.brand}</span>
                <span title={`${b.count} canais`} aria-label={`${b.count} canais`} className={`flex-shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                  on ? 'bg-black/25 text-violet-100' : 'bg-white/[0.04] text-ink-500'
                }`}>
                  {b.count}
                </span>
              </button>
              </Fragment>
            )
          })}
          {hidden > 0 && (
            <button
              type="button"
              onClick={() => setLimit(current => current + SIDEBAR_BRAND_STEP * 2)}
              className="flex min-h-11 w-full items-center rounded-lg px-2.5 py-1.5 text-xs font-bold text-violet-300 transition hover:bg-white/[0.04] hover:text-violet-200 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
            >
              Mostrar mais ({hidden})
            </button>
          )}
        </div>
      )}
    </div>
  )
}

function SidebarItem({ slug, title, count, active, onClick }: SidebarItemProps) {
  const Icon = CATEGORY_ICONS[slug] ?? Layers3
  return (
    <button
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      title={title}
      className={`group flex min-h-11 min-w-0 w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-sm font-semibold transition focus:outline-none focus:ring-2 focus:ring-violet-500/35 md:justify-center md:px-0 desktop:justify-start desktop:px-3 ${
        active
          ? 'border-violet-400/25 bg-violet-400/[0.14] text-white shadow-violet-sm'
          : 'border-transparent text-ink-400 hover:border-white/10 hover:bg-white/[0.035] hover:text-ink-200'
      }`}
    >
      <span className={`flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-lg text-[10px] font-black ${
        active ? 'border-violet-300/30 bg-violet-300/15 text-violet-100' : 'border-white/10 bg-black/20 text-ink-500 group-hover:text-violet-300'
      }`}>
        <Icon size={19} strokeWidth={1.8} aria-hidden="true" />
      </span>
      <span className="min-w-0 flex-1 truncate text-left md:hidden desktop:inline">
        {slug === '__resume__' ? <><span className="md:hidden">Retomar</span><span className="hidden desktop:inline">{title}</span></> : title}
      </span>
      {count > 0 && (
        <span className={`flex-shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] md:hidden desktop:inline ${
          active ? 'bg-black/25 text-violet-100' : 'bg-white/[0.035] text-ink-500 group-hover:text-ink-500'
        }`}>
          <span aria-label={String(count)}>{compactCount(count)}</span>
        </span>
      )}
    </button>
  )
}
