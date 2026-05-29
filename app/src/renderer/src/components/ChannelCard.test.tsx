import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import type { Channel } from '@/types'
import ChannelCard from './ChannelCard'

const channel: Channel = {
  id: 'espn',
  title: 'ESPN HD',
  url: 'http://stream.test/espn.m3u8',
  logo: '',
  group: 'Esportes',
  source: 'br',
  quality: 'HD',
  tvg_id: 'espn',
}

function renderCard(overrides = {}) {
  const value = {
    favorites: [],
    isFavorite: vi.fn().mockReturnValue(false),
    toggleFavorite: vi.fn(),
    history: [],
    pushHistory: vi.fn(),
    removeHistory: vi.fn(),
    clearHistory: vi.fn(),
    nowPlaying: null,
    mpvAvailable: true,
    ...overrides,
  }
  const onPlay = vi.fn()
  render(
    <AppContext.Provider value={value}>
      <ChannelCard channel={channel} onPlay={onPlay} />
    </AppContext.Provider>,
  )
  return { value, onPlay }
}

describe('ChannelCard', () => {
  it('reproduz por clique e teclado sem depender dos botões internos', async () => {
    const user = userEvent.setup()
    const { onPlay } = renderCard()
    const card = screen.getByRole('button', { name: /assistir espn hd/i })

    await user.click(card)
    expect(onPlay).toHaveBeenLastCalledWith(channel, 'inline')

    card.focus()
    await user.keyboard('{Enter}')
    await user.keyboard(' ')
    expect(onPlay).toHaveBeenCalledTimes(3)
  })

  it('aciona favorito, mpv e cópia de URL sem disparar reprodução inline', async () => {
    const user = userEvent.setup()
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    const { value, onPlay } = renderCard({ isFavorite: vi.fn().mockReturnValue(true) })

    await user.click(screen.getByRole('button', { name: /remover favorito/i }))
    expect(value.toggleFavorite).toHaveBeenCalledWith(channel)
    expect(onPlay).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: /abrir espn hd no mpv/i }))
    expect(onPlay).toHaveBeenCalledWith(channel, 'mpv')

    await user.click(screen.getByRole('button', { name: /copiar url de espn hd/i }))
    expect(writeText).toHaveBeenCalledWith(channel.url)
    expect(onPlay).toHaveBeenCalledTimes(1)
  })
})
