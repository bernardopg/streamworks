import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { useFavorites } from './useFavorites'
import type { Channel } from '@/types'

function channel(id: string, title = `Canal ${id}`): Channel {
  return {
    id,
    title,
    url: `http://example.test/${id}.m3u8`,
    logo: '',
    group: 'Esportes',
    source: 'test',
    quality: 'HD',
    tvg_id: id,
  }
}

describe('useFavorites', () => {
  it('carrega favoritos do localStorage e persiste toggles', () => {
    localStorage.setItem('iptv_favorites_v1', JSON.stringify([channel('old')]))

    const { result } = renderHook(() => useFavorites())

    expect(result.current.favorites.map(c => c.id)).toEqual(['old'])
    expect(result.current.isFavorite('old')).toBe(true)

    act(() => result.current.toggle(channel('new')))
    expect(result.current.favorites.map(c => c.id)).toEqual(['new', 'old'])
    expect(JSON.parse(localStorage.getItem('iptv_favorites_v1') ?? '[]').map((c: Channel) => c.id)).toEqual(['new', 'old'])

    act(() => result.current.toggle(channel('old')))
    expect(result.current.favorites.map(c => c.id)).toEqual(['new'])
    expect(result.current.isFavorite('old')).toBe(false)
  })

  it('ignora JSON inválido salvo anteriormente', () => {
    localStorage.setItem('iptv_favorites_v1', '{bad json')

    const { result } = renderHook(() => useFavorites())

    expect(result.current.favorites).toEqual([])
  })
})
