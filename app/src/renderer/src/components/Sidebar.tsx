import type { Category, Channel } from '@/types'
import ChannelLogo from './ChannelLogo'

const CATEGORY_ICONS: Record<string, string> = {
  __favorites__:   '♥',
  __history__:     '◷',
  destaque:        '✦',
  esportes:        '⚽',
  noticias:        '📡',
  'filmes-series': '🎬',
  infantil:        '🎠',
  musica:          '🎵',
  religiosos:      '✝',
  latam:           '🌎',
  portugues:       '🇧🇷',
  internacional:   '🌐',
  oficiais:        '✓',
  todos:           '▤',
}

interface Props {
  categories: Category[]
  activeCategory: string
  onSelectCategory: (slug: string) => void
  onSearch: () => void
  nowPlaying: Channel | null
}

export default function Sidebar({ categories, activeCategory, onSelectCategory, onSearch, nowPlaying }: Props) {
  const hasFavorites = categories.some(c => c.slug === '__favorites__')
  const hasHistory = categories.some(c => c.slug === '__history__')
  const regularCats = categories.filter(c => !c.slug.startsWith('__'))

  return (
    <aside className="w-56 flex-shrink-0 flex flex-col bg-bg-base border-r border-violet-600/10 overflow-y-auto">
      {/* Brand */}
      <div className="px-4 pt-5 pb-3">
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-violet-600 to-violet-800 flex items-center justify-center shadow-violet-sm flex-shrink-0">
            <span className="text-white text-[11px] font-black">IP</span>
          </div>
          <div>
            <div className="text-sm font-bold text-ink-100 leading-tight">IPTV Studio</div>
            <div className="text-[10px] text-emerald-400 font-medium">● ONLINE</div>
          </div>
        </div>
      </div>

      {/* Search */}
      <div className="px-3 mb-3">
        <button
          onClick={onSearch}
          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg
                     bg-bg-elevated text-ink-500 text-sm hover:text-ink-300
                     hover:bg-bg-hover transition-all duration-150 group border border-transparent
                     hover:border-violet-600/15"
        >
          <span className="text-sm group-hover:text-violet-400 transition-colors">🔍</span>
          <span className="flex-1 text-left text-xs">Buscar canais...</span>
          <kbd className="text-[10px] border border-ink-700 rounded px-1 py-0.5 text-ink-700 font-mono">/</kbd>
        </button>
      </div>

      <div className="px-3 mb-2">
        <div className="h-px bg-violet-600/10" />
      </div>

      {/* Virtual categories (favorites + history) */}
      {(hasFavorites || hasHistory) && (
        <>
          <nav className="px-2 space-y-0.5 mb-1">
            <div className="px-1 mb-1.5">
              <span className="text-[10px] font-semibold text-ink-700 uppercase tracking-widest">Pessoal</span>
            </div>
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
              <SidebarItem
                slug="__history__"
                title="Recentes"
                count={categories.find(c => c.slug === '__history__')?.count ?? 0}
                active={activeCategory === '__history__'}
                onClick={() => onSelectCategory('__history__')}
              />
            )}
          </nav>
          <div className="px-3 mb-2">
            <div className="h-px bg-violet-600/10" />
          </div>
        </>
      )}

      {/* Main categories */}
      <nav className="flex-1 px-2 space-y-0.5">
        <div className="px-1 mb-1.5">
          <span className="text-[10px] font-semibold text-ink-700 uppercase tracking-widest">Categorias</span>
        </div>
        {regularCats.map(cat => (
          <SidebarItem
            key={cat.slug}
            slug={cat.slug}
            title={cat.title}
            count={cat.count}
            active={activeCategory === cat.slug}
            onClick={() => onSelectCategory(cat.slug)}
          />
        ))}
      </nav>

      {/* Now playing mini indicator */}
      {nowPlaying && (
        <div className="px-3 py-3 border-t border-violet-600/10 flex-shrink-0">
          <div className="flex items-center gap-2.5 px-2 py-2 rounded-lg bg-bg-elevated border border-emerald-500/20">
            <div className="w-8 h-8 rounded-md overflow-hidden flex-shrink-0 border border-emerald-500/20">
              <ChannelLogo channel={nowPlaying} className="w-full h-full" size="sm" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1 mb-0.5">
                <div className="w-1 h-1 rounded-full bg-emerald-400 animate-pulse" />
                <span className="text-[9px] text-emerald-400 font-semibold uppercase tracking-wider">Tocando</span>
              </div>
              <div className="text-[11px] text-ink-200 font-medium truncate">{nowPlaying.title}</div>
            </div>
          </div>
        </div>
      )}

      {/* Footer */}
      {!nowPlaying && (
        <div className="px-4 py-3 border-t border-violet-600/10 flex-shrink-0">
          <div className="text-[10px] text-ink-700 font-mono">
            :8472
          </div>
        </div>
      )}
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

function SidebarItem({ slug, title, count, active, onClick }: SidebarItemProps) {
  const icon = CATEGORY_ICONS[slug] ?? '◉'
  return (
    <button
      onClick={onClick}
      className={`sidebar-item w-full ${active ? 'active' : ''}`}
    >
      <span className="text-sm w-5 text-center leading-none flex-shrink-0">{icon}</span>
      <span className="flex-1 truncate text-left">{title}</span>
      {count > 0 && (
        <span className={`text-[10px] font-mono flex-shrink-0 ${active ? 'text-violet-400' : 'text-ink-700'}`}>
          {count > 999 ? '999+' : count}
        </span>
      )}
      <span className="dot flex-shrink-0" />
    </button>
  )
}
