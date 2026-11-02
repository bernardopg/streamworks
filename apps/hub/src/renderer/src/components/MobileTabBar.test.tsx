import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import MobileTabBar from './MobileTabBar'

function renderBar(activeCategory: string, menuOpen = false) {
  const props = { onNavigate: vi.fn(), onSearch: vi.fn(), onMenu: vi.fn() }
  render(<MobileTabBar activeCategory={activeCategory} menuOpen={menuOpen} {...props} />)
  return props
}

describe('MobileTabBar', () => {
  it('navega e marca a aba atual', () => {
    const props = renderBar('esportes')
    expect(screen.getByRole('button', { name: 'Ao vivo' })).toHaveAttribute('aria-current', 'page')
    fireEvent.click(screen.getByRole('button', { name: 'Ao vivo' }))
    fireEvent.click(screen.getByRole('button', { name: 'Início' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cinema' }))
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }))
    fireEvent.click(screen.getByRole('button', { name: 'Menu' }))
    expect(props.onNavigate.mock.calls.map(call => call[0])).toEqual(['esportes', '__hub__', '__cinema__'])
    expect(props.onSearch).toHaveBeenCalled()
    expect(props.onMenu).toHaveBeenCalled()
  })

  it('fora do Ao vivo abre Destaque e mostra o menu aberto', () => {
    const props = renderBar('__cinema__', true)
    expect(screen.getByRole('button', { name: 'Cinema' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('button', { name: 'Menu' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Ao vivo' }))
    expect(props.onNavigate).toHaveBeenCalledWith('destaque')
  })
})
