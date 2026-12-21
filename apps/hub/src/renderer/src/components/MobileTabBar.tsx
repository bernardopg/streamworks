import { defaults, pages, type Destination } from '@/lib/workspace'
import { useAppContext } from '@/context/AppContext'
import { CalendarDays, Bookmark, Trophy, Baby, Heart, Clock, Puzzle, PlayCircle, ListMusic, Music } from 'lucide-react'
import { Clapperboard, Home, Menu, Radio, Search } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

interface Props {
  activeCategory: string
  onNavigate: (slug: string) => void
  onSearch: () => void
  onMenu: () => void
  menuOpen: boolean
}

interface Tab {
  label: string
  icon: LucideIcon
  active: boolean
  onClick: () => void
  pressed?: boolean
}

/**
 * Navegação principal no celular (abaixo de `md`). O menu lateral ficava atrás
 * de um hambúrguer no topo, fora do alcance do polegar; no tablet e no desktop
 * o próprio menu lateral cumpre esse papel e esta barra some.
 */
export default function MobileTabBar({ activeCategory, onNavigate, onSearch, onMenu, menuOpen }: Props) {
  // A aba cobre a página do guia e as grades de categoria.
  const ids = useAppContext().workspace?.tabs ?? defaults
  const icons: Record<Destination, LucideIcon> = {
    __hub__:Home, __live__:Radio, __cinema__:Clapperboard, __search__:Search,
    __guide__:CalendarDays, __list__:Bookmark, esportes:Trophy, infantil:Baby, radio:Music,
    __favorites__:Heart, __history__:Clock, __addons__:Puzzle, __resume__:PlayCircle, __playlists__:ListMusic,
  }
  const tabs: Tab[] = ids.map(id => ({
    label: id === '__live__' ? 'Ao vivo' : id === '__resume__' ? 'Retomar' : pages[id],
    icon: icons[id],
    active: (activeCategory === id || (id === '__live__' && !activeCategory.startsWith('__') && !ids.some(k => k === activeCategory))),
    onClick: id === '__search__' ? onSearch : () => onNavigate(id),
  }))
  tabs.push({ label:'Menu', icon:Menu, active:menuOpen, onClick:onMenu, pressed:menuOpen })
  return (
    <nav
      aria-label="Navegação principal"
      className="pb-safe relative z-40 shrink-0 bg-[#0B0B12] shadow-[0_-1px_0_rgba(255,255,255,0.08)] md:hidden"
    >
      <ul className="grid h-[calc(var(--tabbar-height)-var(--safe-bottom))] grid-cols-5">
        {tabs.map(tab => {
          const Icon = tab.icon
          return (
            <li key={tab.label} className="flex min-w-0">
              <button
                type="button"
                onClick={tab.onClick}
                aria-current={tab.active && tab.pressed === undefined ? 'page' : undefined}
                aria-pressed={tab.pressed}
                className={`flex min-w-0 flex-1 flex-col items-center justify-center gap-0.5 text-[10px] font-medium transition focus:outline-none focus-visible:bg-white/5 ${
                  tab.active ? 'text-violet-200' : 'text-ink-400 active:text-white'
                }`}
              >
                <Icon size={19} strokeWidth={tab.active ? 2.4 : 1.8} aria-hidden="true" />
                <span className="max-w-full truncate">{tab.label}</span>
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
