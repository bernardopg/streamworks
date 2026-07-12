import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Category } from '@/types'
import { useSidebarPreferences } from './useSidebarPreferences'

const categories: Category[] = [
  { slug: 'esportes', title: 'Esportes', count: 12 },
  { slug: 'noticias', title: 'Notícias', count: 8 },
  { slug: 'religiosos', title: 'Religiosos', count: 3 },
]

describe('useSidebarPreferences', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.spyOn(Date, 'now').mockReturnValue(1234)
    vi.spyOn(Math, 'random').mockReturnValue(0.42)
  })

  it('oculta, reordena e persiste categorias', () => {
    const { result } = renderHook(() => useSidebarPreferences(categories))

    act(() => result.current.setVisible('religiosos', false))
    expect(result.current.visibleCategories.map(category => category.slug)).toEqual(['esportes', 'noticias'])

    act(() => result.current.move('noticias', -1))
    expect(result.current.allCategories.map(category => category.slug)).toEqual(['noticias', 'esportes', 'religiosos'])

    act(() => expect(result.current.rename('noticias', 'Jornalismo')).toBe(true))
    expect(result.current.allCategories[0].title).toBe('Jornalismo')
    expect(localStorage.getItem('iptv_sidebar_preferences_v1')).toContain('religiosos')
  })

  it('cria e remove uma categoria que combina seções existentes', () => {
    const { result } = renderHook(() => useSidebarPreferences(categories))

    act(() => {
      expect(result.current.addCustom('Minha TV', ['esportes', 'noticias'])).toBe(true)
    })

    const custom = result.current.preferences.custom[0]
    expect(result.current.allCategories.at(-1)).toMatchObject({ title: 'Minha TV', count: 20 })

    act(() => result.current.removeCustom(custom.id))
    expect(result.current.preferences.custom).toEqual([])
  })
})
