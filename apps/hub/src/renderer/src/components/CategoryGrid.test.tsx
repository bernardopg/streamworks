import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { channelToGroup } from '@/lib/groups'
import type { Channel } from '@/types'
import CategoryGrid from './CategoryGrid'
import { fetchChannelGroups } from '@/api/client'

vi.mock('@/api/client', () => ({ fetchChannelGroups: vi.fn() }))

const sportv: Channel = {
  id: 'sportv',
  title: 'SporTV',
  url: 'http://stream.test/sportv.m3u8',
  logo: '',
  group: 'Esportes',
  source: 'test',
  quality: 'HD',
  tvg_id: 'sportv',
}

describe('CategoryGrid', () => {
  it('remove grupos repetidos antes de renderizar os cards', () => {
    const group = channelToGroup(sportv)
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})

    render(
      <AppContext.Provider value={{
        favorites: [], isFavorite: () => false, toggleFavorite: vi.fn(),
        history: [], pushHistory: vi.fn(), removeHistory: vi.fn(), clearHistory: vi.fn(),
        nowPlaying: null, mpvAvailable: true,
      }}>
        <CategoryGrid
          category={{ slug: 'esportes', title: 'Esportes', count: 1 }}
          groups={[group, group]}
          brandFilter={null}
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
        />
      </AppContext.Provider>,
    )

    expect(screen.getAllByRole('button', { name: /assistir sportv/i })).toHaveLength(1)
    expect(consoleError).not.toHaveBeenCalled()
  })

  it('pede o recorte da marca ao servidor em vez de filtrar a página carregada', async () => {
    // A prateleira carregada só tem um SporTV; os outros estão em páginas que o
    // usuário nunca alcançaria com o filtro aplicado no cliente.
    // jsdom não traz IntersectionObserver; o scroll infinito só precisa existir.
    vi.stubGlobal('IntersectionObserver', class {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
      takeRecords(): [] { return [] }
      root = null
      rootMargin = ''
      thresholds = []
    })
    const sportv2 = { ...sportv, id: 'sportv2', title: 'SporTV 2' }
    const sportv3 = { ...sportv, id: 'sportv3', title: 'SporTV 3' }
    vi.mocked(fetchChannelGroups).mockResolvedValue({
      ok: true,
      total: 3,
      offset: 0,
      limit: 60,
      groups: [sportv, sportv2, sportv3].map(channelToGroup),
    })

    render(
      <AppContext.Provider value={{
        favorites: [], isFavorite: () => false, toggleFavorite: vi.fn(),
        history: [], pushHistory: vi.fn(), removeHistory: vi.fn(), clearHistory: vi.fn(),
        nowPlaying: null, mpvAvailable: true,
      }}>
        <CategoryGrid
          category={{ slug: 'esportes', title: 'Esportes', count: 548 }}
          groups={[channelToGroup(sportv)]}
          brandFilter="SPORTV"
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
        />
      </AppContext.Provider>,
    )

    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /assistir sportv/i })).toHaveLength(3)
    })
    expect(fetchChannelGroups).toHaveBeenCalledWith(
      expect.objectContaining({ category: 'esportes', brand: 'SPORTV' }),
    )
  })
})
