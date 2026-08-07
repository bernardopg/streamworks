import { describe, expect, it, vi } from 'vitest'
import { renderHook } from '@testing-library/react'
import { useArrowNav } from './useArrowNav'

/**
 * jsdom não implementa layout: offsetParent é sempre null e offsetTop é 0.
 * Precisamos mockar para que o hook encontre os cards e calcule colunas.
 */
function mockLayout(cards: HTMLElement[], cols: number) {
  for (const card of cards) {
    Object.defineProperty(card, 'offsetParent', { configurable: true, value: document.body })
    Object.defineProperty(card, 'offsetTop', {
      configurable: true,
      value: Math.floor(cards.indexOf(card) / cols) * 50,
    })
  }
}

function setupCards(count: number, cols = count): HTMLElement {
  document.body.innerHTML = ''
  const container = document.createElement('div')
  const cardEls: HTMLElement[] = []
  for (let i = 0; i < count; i++) {
    const card = document.createElement('button')
    card.setAttribute('data-card', '')
    card.tabIndex = 0
    container.appendChild(card)
    cardEls.push(card)
  }
  document.body.appendChild(container)
  mockLayout(cardEls, cols)
  return container
}

function fireKey(container: HTMLElement, cardIdx: number, key: string) {
  const cards = container.querySelectorAll('[data-card]')
  if (cardIdx >= 0 && cardIdx < cards.length) {
    ;(cards[cardIdx] as HTMLElement).focus()
  }
  return {
    key,
    currentTarget: container,
    preventDefault: vi.fn(),
  } as unknown as React.KeyboardEvent<HTMLElement>
}

describe('useArrowNav', () => {
  it('retorna função callback', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    expect(typeof result.current).toBe('function')
  })

  it('ignora teclas que não são setas/Home/End', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    const event = fireKey(container, 0, 'Enter')
    expect(() => result.current(event)).not.toThrow()
  })

  it('não faz nada sem cards visíveis', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = document.createElement('div')
    document.body.appendChild(container)
    const event = fireKey(container, -1, 'ArrowRight')
    expect(() => result.current(event)).not.toThrow()
  })

  it('row: ArrowRight avança para próximo card', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    const event = fireKey(container, 0, 'ArrowRight')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    expect(document.activeElement).toStrictEqual(cards[1])
  })

  it('row: ArrowLeft volta para card anterior', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    const event = fireKey(container, 2, 'ArrowLeft')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    expect(document.activeElement).toStrictEqual(cards[1])
  })

  it('row: ArrowRight no último não passa do limite', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    const event = fireKey(container, 2, 'ArrowRight')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    expect(document.activeElement).toStrictEqual(cards[2])
  })

  it('row: ArrowLeft no primeiro não vai para negativo', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    const event = fireKey(container, 0, 'ArrowLeft')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    expect(document.activeElement).toStrictEqual(cards[0])
  })

  it('row: ArrowUp/ArrowDown são ignorados', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    const event = fireKey(container, 0, 'ArrowDown')
    result.current(event)
    expect(event.preventDefault).not.toHaveBeenCalled()
  })

  it('Home foca o primeiro card', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    const event = fireKey(container, 2, 'Home')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    expect(document.activeElement).toStrictEqual(cards[0])
  })

  it('End foca o último card', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    const event = fireKey(container, 0, 'End')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    expect(document.activeElement).toStrictEqual(cards[2])
  })

  it('não age quando o foco não está num card', () => {
    const { result } = renderHook(() => useArrowNav('row'))
    const container = setupCards(3)
    container.focus()
    const event = fireKey(container, -1, 'ArrowRight')
    result.current(event)
    expect(event.preventDefault).not.toHaveBeenCalled()
  })

  it('grid: ArrowDown avança uma linha', () => {
    const { result } = renderHook(() => useArrowNav('grid'))
    // 6 cards em 3 colunas = 2 linhas
    const container = setupCards(6, 3)
    const event = fireKey(container, 0, 'ArrowDown')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    // idx 0 + cols 3 = idx 3
    expect(document.activeElement).toStrictEqual(cards[3])
  })

  it('grid: ArrowUp volta uma linha', () => {
    const { result } = renderHook(() => useArrowNav('grid'))
    const container = setupCards(6, 3)
    const event = fireKey(container, 4, 'ArrowUp')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    // idx 4 - cols 3 = idx 1
    expect(document.activeElement).toStrictEqual(cards[1])
  })

  it('grid: ArrowRight funciona igual ao row', () => {
    const { result } = renderHook(() => useArrowNav('grid'))
    const container = setupCards(3, 3)
    const event = fireKey(container, 0, 'ArrowRight')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    expect(document.activeElement).toStrictEqual(cards[1])
  })

  it('grid: ArrowLeft funciona igual ao row', () => {
    const { result } = renderHook(() => useArrowNav('grid'))
    const container = setupCards(3, 3)
    const event = fireKey(container, 2, 'ArrowLeft')
    result.current(event)
    const cards = container.querySelectorAll('[data-card]')
    expect(document.activeElement).toStrictEqual(cards[1])
  })

  it('mesmo hook com layout diferente é callback diferente', () => {
    const { result: rowResult } = renderHook(() => useArrowNav('row'))
    const { result: gridResult } = renderHook(() => useArrowNav('grid'))
    expect(rowResult.current).not.toBe(gridResult.current)
  })
})
