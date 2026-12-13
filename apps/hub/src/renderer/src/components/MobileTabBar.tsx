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
  const live = !activeCategory.startsWith('__') || activeCategory === '__live__'
  const tabs: Tab[] = [
    { label: 'Início', icon: Home, active: activeCategory === '__hub__', onClick: () => onNavigate('__hub__') },
    { label: 'Ao vivo', icon: Radio, active: live, onClick: () => onNavigate('__live__') },
    { label: 'Cinema', icon: Clapperboard, active: activeCategory === '__cinema__', onClick: () => onNavigate('__cinema__') },
    { label: 'Buscar', icon: Search, active: false, onClick: onSearch },
    { label: 'Menu', icon: Menu, active: menuOpen, onClick: onMenu, pressed: menuOpen },
  ]
  return (
    <nav
      aria-label="Navegação principal"
      className="pb-safe px-safe fixed inset-x-0 bottom-0 z-40 border-t border-white/10 bg-[#0B0B12]/95 backdrop-blur-xl md:hidden"
    >
      <ul className="grid h-14 grid-cols-5">
        {tabs.map(tab => {
          const Icon = tab.icon
          return (
            <li key={tab.label} className="flex">
              <button
                type="button"
                onClick={tab.onClick}
                aria-current={tab.active && tab.pressed === undefined ? 'page' : undefined}
                aria-pressed={tab.pressed}
                className={`flex flex-1 flex-col items-center justify-center gap-0.5 text-[10px] font-bold transition focus:outline-none focus-visible:bg-white/5 ${
                  tab.active ? 'text-violet-200' : 'text-ink-400 active:text-white'
                }`}
              >
                <Icon size={21} strokeWidth={tab.active ? 2.4 : 1.8} aria-hidden="true" />
                {tab.label}
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
