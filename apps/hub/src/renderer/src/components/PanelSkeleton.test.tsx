import { render } from '@testing-library/react'
import { renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { BlockSkeleton, CardGridSkeleton, RowsSkeleton } from './PanelSkeleton'
import { useAppContext } from '@/context/AppContext'

describe('PanelSkeleton', () => {
  it('renderiza a quantidade pedida e os padrões', () => {
    const { container, rerender } = render(<CardGridSkeleton cards={3} />)
    expect(container.querySelectorAll('.skeleton')).toHaveLength(3)
    rerender(<CardGridSkeleton />)
    expect(container.querySelectorAll('.skeleton')).toHaveLength(8)
    rerender(<RowsSkeleton rows={2} />)
    expect(container.querySelectorAll('.skeleton')).toHaveLength(2)
    rerender(<RowsSkeleton />)
    expect(container.querySelectorAll('.skeleton')).toHaveLength(6)
    rerender(<BlockSkeleton height="h-10" />)
    expect(container.querySelector('.h-10')).not.toBeNull()
    rerender(<BlockSkeleton />)
    expect(container.querySelector('.h-40')).not.toBeNull()
  })
})

describe('AppContext padrão', () => {
  it('fora do provider é inerte e seguro', () => {
    const { result } = renderHook(() => useAppContext())
    const ctx = result.current
    const group = { key: 'k' } as Parameters<typeof ctx.isFavorite>[0]
    expect(ctx.isFavorite(group)).toBe(false)
    expect(ctx.importFavorites([])).toBe(0)
    expect(ctx.vodProgressFor('x')).toBeUndefined()
    expect(() => {
      ctx.toggleFavorite(group)
      ctx.refreshFavorites()
      ctx.pushHistory({} as never)
      ctx.removeHistory('x')
      ctx.clearHistory()
      ctx.saveVodProgress({} as never, 1, 2)
    }).not.toThrow()
    expect(ctx.mpvAvailable).toBe(false)
  })
})
