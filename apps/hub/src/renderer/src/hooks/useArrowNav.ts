import { useCallback } from 'react'

/**
 * Navegação por setas entre cards focáveis dentro de um container.
 * - 'row': ← → movem entre cards; ↑↓ ignorados.
 * - 'grid': ← → ↑ ↓ movem na grade (colunas inferidas pela posição X dos cards).
 * Home/End vão para o primeiro/último. Só atua quando o foco está num card.
 */
export function useArrowNav(layout: 'row' | 'grid') {
  return useCallback((e: React.KeyboardEvent<HTMLElement>) => {
    const keys = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End']
    if (!keys.includes(e.key)) return

    const container = e.currentTarget
    const cards = Array.from(
      container.querySelectorAll<HTMLElement>(':scope > [data-card], :scope > * > [data-card]'),
    ).filter(el => el.offsetParent !== null)
    if (cards.length === 0) return

    const active = document.activeElement as HTMLElement | null
    const idx = active ? cards.indexOf(active) : -1
    if (idx === -1) return // foco não está num card → deixa o comportamento padrão

    let next = idx
    if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = cards.length - 1
    else if (layout === 'row') {
      if (e.key === 'ArrowRight') next = Math.min(idx + 1, cards.length - 1)
      else if (e.key === 'ArrowLeft') next = Math.max(idx - 1, 0)
      else return
    } else {
      // grid: infere nº de colunas pela contagem de cards na 1ª linha (mesmo top).
      const top0 = cards[0].offsetTop
      const cols = cards.filter(c => c.offsetTop === top0).length || 1
      if (e.key === 'ArrowRight') next = Math.min(idx + 1, cards.length - 1)
      else if (e.key === 'ArrowLeft') next = Math.max(idx - 1, 0)
      else if (e.key === 'ArrowDown') next = Math.min(idx + cols, cards.length - 1)
      else if (e.key === 'ArrowUp') next = Math.max(idx - cols, 0)
    }

    if (next !== idx) {
      e.preventDefault()
      cards[next].focus()
      cards[next].scrollIntoView({ block: 'nearest', inline: 'nearest' })
    }
  }, [layout])
}
