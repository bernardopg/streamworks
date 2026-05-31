import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { fetchChannelGroups } from '@/api/client'
import { channelToGroup } from '@/lib/groups'
import type { Channel } from '@/types'
import Hero from './Hero'

vi.mock('@/api/client', () => ({
  fetchChannelGroups: vi.fn(),
}))

function channel(id: string, title: string): Channel {
  return {
    id,
    title,
    url: `http://example.test/${id}.m3u8`,
    logo: '',
    group: 'Destaques',
    source: 'test',
    quality: 'FHD',
    tvg_id: id,
  }
}

function renderHero(mpvAvailable = true) {
  const onPlay = vi.fn()
  const value = {
    favorites: [],
    isFavorite: vi.fn().mockReturnValue(false),
    toggleFavorite: vi.fn(),
    history: [],
    pushHistory: vi.fn(),
    removeHistory: vi.fn(),
    clearHistory: vi.fn(),
    nowPlaying: null,
    mpvAvailable,
  }
  render(
    <AppContext.Provider value={value}>
      <Hero channel={channel('initial', 'Inicial')} onPlay={onPlay} />
    </AppContext.Provider>,
  )
  return { onPlay }
}

describe('Hero', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(fetchChannelGroups).mockResolvedValue({
      ok: true,
      total: 2,
      offset: 0,
      limit: 8,
      groups: [channelToGroup(channel('one', 'Canal Um')), channelToGroup(channel('two', 'Canal Dois'))],
    })
  })

  it('carrega destaques e permite reproduzir, abrir no mpv e copiar URL', async () => {
    const user = userEvent.setup()
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    const { onPlay } = renderHero(true)

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Canal Um' })).toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: /assistir agora/i }))
    await user.click(screen.getByRole('button', { name: /abrir no mpv/i }))
    await user.click(screen.getByRole('button', { name: /copiar url/i }))

    expect(fetchChannelGroups).toHaveBeenCalledWith({ category: 'destaque', limit: 8 })
    expect(onPlay).toHaveBeenNthCalledWith(1, expect.objectContaining({ id: 'one' }), 'inline', undefined)
    expect(onPlay).toHaveBeenNthCalledWith(2, expect.objectContaining({ id: 'one' }), 'mpv', undefined)
    expect(writeText).toHaveBeenCalledWith('http://example.test/one.m3u8')
  })

  it('troca o destaque pelo controle de paginação e esconde mpv quando indisponível', async () => {
    const user = userEvent.setup()
    const { onPlay } = renderHero(false)

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Canal Um' })).toBeInTheDocument())
    expect(screen.queryByRole('button', { name: /abrir no mpv/i })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /selecionar destaque 2/i }))
    expect(screen.getByRole('heading', { name: 'Canal Dois' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /assistir agora/i }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'two' }), 'inline', undefined)
  })
})
