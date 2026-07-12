import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { channelToGroup } from '@/lib/groups'
import type { Channel } from '@/types'
import CategoryGrid from './CategoryGrid'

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
})
