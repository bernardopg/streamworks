import { Fragment, useState } from 'react'
import type { Category, Channel } from '@/types'
import { backendHost } from '@/api/client'
import ChannelLogo from './ChannelLogo'
import { SIDEBAR_BRAND_STEP, visibleBrands } from '@/lib/brandList'
import BrandMark from './BrandMark'
import {
  BadgeCheck, Baby, Bug, ChevronRight, Church, CircleUserRound,
  Clapperboard, Clock3, Film, Globe2, Heart, Home, Languages, Layers3, ListMusic, ListVideo,
  Music2, Newspaper, Radio, RadioTower, Search, Settings, Sparkles, Trophy, Wrench,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

// `kind: 'sport'` marca modalidades (NBA, Lutas...) que o backend lista antes
// das emissoras; o filtro usa o mesmo parâmetro `brand`.
export interface BrandEntry { brand: string; count: number; kind?: 'sport' | 'brand' }

const CATEGORY_ICONS: Record<string, LucideIcon> = {
  __hub__: Home,
  __operations__: Wrench,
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
  onSearch: () => void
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
  onSelectCategory, onSelectBrand, onExpandCategory, onSearch, onClearHistory, nowPlaying,
}: Props) {
  const hasFavorites = categories.some(c => c.slug === '__favorites__')
  const hasHistory = categories.some(c => c.slug === '__history__')
  const regularCats = categories.filter(c => !c.slug.startsWith('__') && c.slug !== 'destaque')
  const [expanded, setExpanded] = useState<string | null>(activeCategory)

  // Mantém a categoria ativa expandida quando trocada por fora (ex: busca, hero).
  // Ajuste durante o render quando a categoria ativa muda (estado derivado).
  const [previousActive, setPreviousActive] = useState(activeCategory)
  if (previousActive !== activeCategory) {
    setPreviousActive(activeCategory)
    if (!activeCategory.startsWith('__')) setExpanded(activeCategory)
  }

  return (
    <aside className="flex h-full w-[min(86vw,320px)] flex-shrink-0 flex-col overflow-y-auto overflow-x-hidden border-r border-white/10 bg-[#07070D]/95 pb-safe backdrop-blur-xl md:w-20 desktop:w-72 desktop:bg-[#07070D]/88" aria-label="Navegação da biblioteca">
      <div className="px-4 pb-4 pt-5 md:px-2 desktop:px-4">
        <div className="mb-4 rounded-2xl border border-white/10 bg-white/[0.035] p-3 md:p-2 desktop:p-3">
          <div className="mb-1 flex items-center gap-2 md:justify-center desktop:justify-start">
            <BrandMark className="h-8 w-8 flex-shrink-0" />
            <div className="min-w-0 md:hidden desktop:block">
              <div className="text-sm font-black leading-tight tracking-tight text-white">StreamWorks</div>
              <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-emerald-300">hub local</div>
            </div>
          </div>
          {/* Só no drawer de telas estreitas: acima de md a busca mora na barra de título. */}
          <button
            onClick={onSearch}
            className="mt-3 flex min-h-11 w-full items-center gap-2.5 rounded-xl border border-white/10 bg-black/25 px-3 py-2.5 text-sm text-ink-400 transition hover:border-violet-400/25 hover:bg-violet-400/10 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40 md:hidden"
            aria-label="Abrir busca global de canais"
            title="Buscar (/)"
          >
            <Search size={16} className="text-violet-300" aria-hidden="true" />
            <span className="flex-1 text-left text-xs font-semibold md:hidden desktop:inline">Buscar canais</span>
            {/* Tailwind 4 normaliza <kbd> para line-height menor; fixar o
                ritmo preserva os 26 px originais dos atalhos no sidebar. */}
            <div className="flex items-center gap-1 leading-5 md:hidden desktop:flex">
              <kbd className="rounded border border-white/10 bg-white/[0.035] px-1.5 py-0.5 font-mono text-[10px] text-ink-500">/</kbd>
              <span className="text-[10px] text-ink-500">ou</span>
              <kbd className="rounded border border-white/10 bg-white/[0.035] px-1.5 py-0.5 font-mono text-[10px] text-ink-500">Ctrl K</kbd>
            </div>
          </button>
        </div>
      </div>

      <nav className="px-3 pb-3 md:px-2 desktop:px-3" aria-label="Início">
        <div className="space-y-1">
          <SidebarItem
            slug={HUB_SLUG}
            title="Hub"
            count={0}
            active={activeCategory === HUB_SLUG}
            onClick={() => onSelectCategory(HUB_SLUG)}
          />
          <SidebarItem
            slug={LIVE_SLUG}
            title="Ao vivo"
            count={0}
            active={activeCategory === 'destaque'}
            onClick={() => onSelectCategory('destaque')}
          />
          <SidebarItem
            slug={CINEMA_SLUG}
            title="Cinema"
            count={0}
            active={activeCategory === CINEMA_SLUG}
            onClick={() => onSelectCategory(CINEMA_SLUG)}
          />
          <SidebarItem
            slug={PLAYLISTS_SLUG}
            title="Playlists"
            count={0}
            active={activeCategory === PLAYLISTS_SLUG}
            onClick={() => onSelectCategory(PLAYLISTS_SLUG)}
          />
          <SidebarItem
            slug={OPERATIONS_SLUG}
            title="Operações"
            count={0}
            active={activeCategory === OPERATIONS_SLUG}
            onClick={() => onSelectCategory(OPERATIONS_SLUG)}
          />
        </div>
      </nav>

      {(hasFavorites || hasHistory) && (
        <nav className="px-3 pb-3 md:px-2 desktop:px-3">
          <SectionTitle>Pessoal</SectionTitle>
          <div className="space-y-1">
            {hasFavorites && (
              <SidebarItem
                slug="__favorites__"
                title="Favoritos"
                count={categories.find(c => c.slug === '__favorites__')?.count ?? 0}
                active={activeCategory === '__favorites__'}
                onClick={() => onSelectCategory('__favorites__')}
              />
            )}
            {hasHistory && (
              <div className="flex items-center gap-1">
                <div className="flex-1">
                  <SidebarItem
                    slug="__history__"
                    title="Recentes"
                    count={categories.find(c => c.slug === '__history__')?.count ?? 0}
                    active={activeCategory === '__history__'}
                    onClick={() => onSelectCategory('__history__')}
                  />
                </div>
                {onClearHistory && (
                  <button
                    onClick={onClearHistory}
                    title="Limpar histórico"
                    aria-label="Limpar histórico de reprodução"
                    className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg text-ink-500 transition touch:h-11 touch:w-11 hover:bg-red-500/10 hover:text-red-400 focus:outline-none focus:ring-2 focus:ring-red-500/30 md:hidden desktop:flex"
                  >
                    ✕
                  </button>
                )}
              </div>
            )}
          </div>
        </nav>
      )}

      <nav className="flex-1 px-3 pb-4 md:px-2 desktop:px-3">
        <SectionTitle>Categorias</SectionTitle>
        <div className="space-y-1">
          {regularCats.map(cat => (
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
          ))}
        </div>
      </nav>

      <nav className="px-3 pb-4 md:px-2 desktop:px-3">
        <SectionTitle>Sistema</SectionTitle>
        <div className="space-y-1">
          {SYSTEM_ITEMS.map(item => (
            <SidebarItem
              key={item.slug}
              slug={item.slug}
              title={item.title}
              count={0}
              active={activeCategory === item.slug}
              onClick={() => onSelectCategory(item.slug)}
            />
          ))}
        </div>
      </nav>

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
      ) : (
        <div className="flex-shrink-0 border-t border-white/10 px-4 py-3 font-mono text-[10px] text-ink-500 md:hidden desktop:block">
          backend {backendHost()}
        </div>
      )}
    </aside>
  )
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return (
    <div className="mb-2 px-2 text-[10px] font-black uppercase tracking-[0.22em] text-ink-500 md:hidden desktop:block">
      {children}
    </div>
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
      <div className={`group flex min-h-11 w-full items-center gap-2 rounded-xl border pl-3 pr-1.5 transition md:justify-center md:pl-0 md:pr-0 desktop:justify-start desktop:pl-3 desktop:pr-1.5 ${
        active
          ? 'border-violet-400/25 bg-violet-400/[0.14] text-white shadow-violet-sm'
          : 'border-transparent text-ink-500 hover:border-white/10 hover:bg-white/[0.035] hover:text-ink-200'
      }`}>
        <button
          onClick={onSelect}
          aria-current={active ? 'page' : undefined}
          title={category.title}
          className="flex min-h-11 flex-1 items-center gap-3 py-2.5 text-sm font-semibold focus:outline-none md:justify-center desktop:justify-start"
        >
          <span className={`flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-lg border text-[10px] font-black ${
            active ? 'border-violet-300/30 bg-violet-300/15 text-violet-100' : 'border-white/10 bg-black/20 text-ink-500 group-hover:text-violet-300'
          }`}>
            <Icon size={15} strokeWidth={2} aria-hidden="true" />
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
            className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg text-ink-500 transition hover:bg-white/10 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/35 md:hidden desktop:flex"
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
              className="flex min-h-9 w-full items-center rounded-lg px-2.5 py-1.5 text-xs font-bold text-violet-300 transition hover:bg-white/[0.04] hover:text-violet-200 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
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
      className={`group flex min-h-11 w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-sm font-semibold transition focus:outline-none focus:ring-2 focus:ring-violet-500/35 md:justify-center md:px-0 desktop:justify-start desktop:px-3 ${
        active
          ? 'border-violet-400/25 bg-violet-400/[0.14] text-white shadow-violet-sm'
          : 'border-transparent text-ink-500 hover:border-white/10 hover:bg-white/[0.035] hover:text-ink-200'
      }`}
    >
      <span className={`flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-lg border text-[10px] font-black ${
        active ? 'border-violet-300/30 bg-violet-300/15 text-violet-100' : 'border-white/10 bg-black/20 text-ink-500 group-hover:text-violet-300'
      }`}>
        <Icon size={15} strokeWidth={2} aria-hidden="true" />
      </span>
      <span className="min-w-0 flex-1 truncate text-left md:hidden desktop:inline">{title}</span>
      {count > 0 && (
        <span className={`flex-shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] md:hidden desktop:inline ${
          active ? 'bg-black/25 text-violet-100' : 'bg-white/[0.035] text-ink-500 group-hover:text-ink-500'
        }`}>
          <span title={`${count} canais`} aria-label={`${count} canais`}>{compactCount(count)}</span>
        </span>
      )}
    </button>
  )
}
