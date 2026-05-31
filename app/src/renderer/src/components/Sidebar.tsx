import { useState, useEffect } from 'react'
import type { Category, Channel } from '@/types'
import ChannelLogo from './ChannelLogo'

export interface BrandEntry { brand: string; count: number }

const CATEGORY_ICONS: Record<string, string> = {
  __favorites__:   '♥',
  __history__:     '↺',
  destaque:        '✦',
  esportes:        '●',
  noticias:        '◆',
  'filmes-series': '▣',
  infantil:        '◇',
  musica:          '♪',
  religiosos:      '✚',
  latam:           '◌',
  portugues:       'BR',
  internacional:   '◎',
  oficiais:        '✓',
  todos:           '▤',
  __stats__:       '◷',
  __debug__:       '⛏',
  __settings__:    '⚙',
  __profile__:     '◐',
}

// Itens do grupo "Sistema" — seções dedicadas (não-categorias) renderizadas no
// painel central via slugs virtuais, igual a __favorites__/__history__.
export const SYSTEM_ITEMS: { slug: string; title: string }[] = [
  { slug: '__stats__', title: 'Estatísticas' },
  { slug: '__debug__', title: 'Debug' },
  { slug: '__settings__', title: 'Configurações' },
  { slug: '__profile__', title: 'Perfil' },
]
export const SYSTEM_SLUGS = SYSTEM_ITEMS.map(i => i.slug)

interface Props {
  categories: Category[]
  activeCategory: string
  activeBrand?: string | null
  brandsByCategory?: Record<string, BrandEntry[]>
  onSelectCategory: (slug: string) => void
  onSelectBrand?: (slug: string, brand: string) => void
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
  onSelectCategory, onSelectBrand, onSearch, onClearHistory, nowPlaying,
}: Props) {
  const hasFavorites = categories.some(c => c.slug === '__favorites__')
  const hasHistory = categories.some(c => c.slug === '__history__')
  const regularCats = categories.filter(c => !c.slug.startsWith('__'))
  const [expanded, setExpanded] = useState<string | null>(activeCategory)

  // Mantém a categoria ativa expandida quando trocada por fora (ex: busca, hero).
  useEffect(() => {
    if (!activeCategory.startsWith('__')) setExpanded(activeCategory)
  }, [activeCategory])

  return (
    <aside className="flex h-full w-72 max-w-[85vw] flex-shrink-0 flex-col overflow-y-auto border-r border-white/10 bg-[#07070D]/95 backdrop-blur-xl lg:bg-[#07070D]/88" aria-label="Navegação da biblioteca">
      <div className="px-4 pb-4 pt-5">
        <div className="mb-4 rounded-2xl border border-white/10 bg-white/[0.035] p-3">
          <div className="mb-1 flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl border border-violet-400/25 bg-violet-400/10 text-[11px] font-black text-violet-100 shadow-violet-sm">
              IP
            </div>
            <div className="min-w-0">
              <div className="text-sm font-black leading-tight tracking-tight text-white">IPTV Studio</div>
              <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-emerald-300">local control</div>
            </div>
          </div>
          <button
            onClick={onSearch}
            className="mt-3 flex min-h-11 w-full items-center gap-2.5 rounded-xl border border-white/10 bg-black/25 px-3 py-2.5 text-sm text-ink-400 transition hover:border-violet-400/25 hover:bg-violet-400/10 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            aria-label="Abrir busca global de canais"
            title="Buscar (/)"
          >
            <span className="text-violet-300">⌕</span>
            <span className="flex-1 text-left text-xs font-semibold">Buscar canais</span>
            <div className="flex items-center gap-1">
              <kbd className="rounded border border-white/10 bg-white/[0.035] px-1.5 py-0.5 font-mono text-[10px] text-ink-500">/</kbd>
              <span className="text-[10px] text-ink-700">ou</span>
              <kbd className="rounded border border-white/10 bg-white/[0.035] px-1.5 py-0.5 font-mono text-[10px] text-ink-500">Ctrl K</kbd>
            </div>
          </button>
        </div>
      </div>

      {(hasFavorites || hasHistory) && (
        <nav className="px-3 pb-3">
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
                    className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg text-ink-700 transition hover:bg-red-500/10 hover:text-red-400 focus:outline-none focus:ring-2 focus:ring-red-500/30"
                  >
                    ✕
                  </button>
                )}
              </div>
            )}
          </div>
        </nav>
      )}

      <nav className="flex-1 px-3 pb-4">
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
              onToggle={() => setExpanded(prev => (prev === cat.slug ? null : cat.slug))}
              onSelectBrand={brand => onSelectBrand?.(cat.slug, brand)}
            />
          ))}
        </div>
      </nav>

      <nav className="px-3 pb-4">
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
        <div className="flex-shrink-0 border-t border-white/10 p-3">
          <div className="rounded-2xl border border-emerald-400/20 bg-emerald-400/10 p-2.5">
            <div className="mb-2 flex items-center gap-1.5 text-[10px] font-black uppercase tracking-[0.18em] text-emerald-300">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-300 animate-pulse" />
              Ao vivo
            </div>
            <div className="flex items-center gap-2.5">
              <div className="h-10 w-10 flex-shrink-0 overflow-hidden rounded-xl border border-emerald-400/20">
                <ChannelLogo channel={nowPlaying} className="h-full w-full" size="sm" />
              </div>
              <div className="min-w-0 flex-1 text-xs font-bold leading-snug text-white line-clamp-2">{nowPlaying.title}</div>
            </div>
          </div>
        </div>
      ) : (
        <div className="flex-shrink-0 border-t border-white/10 px-4 py-3 font-mono text-[10px] text-ink-700">
          backend 127.0.0.1:8472
        </div>
      )}
    </aside>
  )
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return (
    <div className="mb-2 px-2 text-[10px] font-black uppercase tracking-[0.22em] text-ink-700">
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
  const icon = CATEGORY_ICONS[category.slug] ?? '◉'
  // Só vale a pena dropdown quando há marca com >1 canal (senão é lista plana de 1:1).
  const meaningfulBrands = brands.filter(b => b.count > 1)
  const canExpand = brands.length > 1
  const open = expanded && canExpand

  return (
    <div>
      <div className={`group flex min-h-11 w-full items-center gap-2 rounded-xl border pl-3 pr-1.5 transition ${
        active
          ? 'border-violet-400/25 bg-violet-400/[0.14] text-white shadow-violet-sm'
          : 'border-transparent text-ink-500 hover:border-white/10 hover:bg-white/[0.035] hover:text-ink-200'
      }`}>
        <button
          onClick={onSelect}
          aria-current={active ? 'page' : undefined}
          className="flex min-h-11 flex-1 items-center gap-3 py-2.5 text-sm font-semibold focus:outline-none"
        >
          <span className={`flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-lg border text-[10px] font-black ${
            active ? 'border-violet-300/30 bg-violet-300/15 text-violet-100' : 'border-white/10 bg-black/20 text-ink-500 group-hover:text-violet-300'
          }`}>
            {icon}
          </span>
          <span className="min-w-0 flex-1 truncate text-left">{category.title}</span>
          {category.count > 0 && (
            <span className={`flex-shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] ${
              active ? 'bg-black/25 text-violet-100' : 'bg-white/[0.035] text-ink-700 group-hover:text-ink-500'
            }`}>
              {compactCount(category.count)}
            </span>
          )}
        </button>
        {canExpand && (
          <button
            onClick={onToggle}
            aria-label={open ? `Recolher ${category.title}` : `Expandir ${category.title}`}
            aria-expanded={open}
            className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg text-ink-600 transition hover:bg-white/10 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/35"
          >
            <span className={`text-[10px] transition-transform duration-200 ${open ? 'rotate-90' : ''}`}>▶</span>
          </button>
        )}
      </div>

      {open && (
        <div className="mb-1 ml-5 mt-1 space-y-0.5 border-l border-white/10 pl-2 animate-fade-in">
          {(meaningfulBrands.length > 0 ? meaningfulBrands : brands).map(b => {
            const on = activeBrand === b.brand
            return (
              <button
                key={b.brand}
                onClick={() => onSelectBrand(b.brand)}
                aria-pressed={on}
                className={`flex min-h-9 w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium transition focus:outline-none focus:ring-2 focus:ring-violet-500/30 ${
                  on
                    ? 'bg-violet-500/20 text-violet-100'
                    : 'text-ink-500 hover:bg-white/[0.04] hover:text-ink-200'
                }`}
              >
                <span className="min-w-0 flex-1 truncate text-left">{b.brand}</span>
                <span className={`flex-shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                  on ? 'bg-black/25 text-violet-100' : 'bg-white/[0.04] text-ink-700'
                }`}>
                  {b.count}
                </span>
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

function SidebarItem({ slug, title, count, active, onClick }: SidebarItemProps) {
  const icon = CATEGORY_ICONS[slug] ?? '◉'
  return (
    <button
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      className={`group flex min-h-11 w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-sm font-semibold transition focus:outline-none focus:ring-2 focus:ring-violet-500/35 ${
        active
          ? 'border-violet-400/25 bg-violet-400/[0.14] text-white shadow-violet-sm'
          : 'border-transparent text-ink-500 hover:border-white/10 hover:bg-white/[0.035] hover:text-ink-200'
      }`}
    >
      <span className={`flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-lg border text-[10px] font-black ${
        active ? 'border-violet-300/30 bg-violet-300/15 text-violet-100' : 'border-white/10 bg-black/20 text-ink-500 group-hover:text-violet-300'
      }`}>
        {icon}
      </span>
      <span className="min-w-0 flex-1 truncate text-left">{title}</span>
      {count > 0 && (
        <span className={`flex-shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] ${
          active ? 'bg-black/25 text-violet-100' : 'bg-white/[0.035] text-ink-700 group-hover:text-ink-500'
        }`}>
          {compactCount(count)}
        </span>
      )}
    </button>
  )
}
