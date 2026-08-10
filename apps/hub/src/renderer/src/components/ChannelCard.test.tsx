import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import { channelToGroup } from '@/lib/groups'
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

const singleGroup = channelToGroup(channel)

function makeVariant(over: Partial<ChannelVariant>): ChannelVariant {
  return { ...channel, label: `${channel.quality} · ${channel.source}`, ...over }
}

const multiGroup: ChannelGroup = {
  key: 'ESPN',
  display_name: 'ESPN',
  logo: '',
  group: 'Esportes',
  quality: 'FHD',
  qualities: ['FHD', 'HD'],
  variant_count: 2,
  primary: makeVariant({ id: 'espn-fhd', quality: 'FHD', source: 'fonte-a', label: 'FHD · fonte-a' }),
  variants: [
    makeVariant({ id: 'espn-fhd', quality: 'FHD', source: 'fonte-a', label: 'FHD · fonte-a' }),
    makeVariant({ id: 'espn-hd', quality: 'HD', source: 'fonte-b', label: 'HD · fonte-b' }),
  ],
}

function renderCard(group: ChannelGroup = singleGroup, overrides = {}) {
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
      <ChannelCard group={group} onPlay={onPlay} />
    </AppContext.Provider>,
  )
  return { value, onPlay }
}

describe('ChannelCard', () => {
  it('grupo com 1 variante reproduz direto por clique e teclado', async () => {
    const user = userEvent.setup()
    const { onPlay } = renderCard()
    const card = screen.getByRole('button', { name: /assistir espn hd/i })

    await user.click(card)
    expect(onPlay).toHaveBeenLastCalledWith(singleGroup.primary, 'inline', undefined)

    card.focus()
    await user.keyboard('{Enter}')
    await user.keyboard(' ')
    expect(onPlay).toHaveBeenCalledTimes(3)
  })

  it('mostra a bandeira do país quando o grupo tem origem detectada', () => {
    renderCard({ ...singleGroup, country: 'BR' })

    expect(screen.getByLabelText('Brasil')).toHaveTextContent('🇧🇷')
  })

  it('grupo com várias variantes abre o seletor e reproduz a variante escolhida', async () => {
    const user = userEvent.setup()
    const { onPlay } = renderCard(multiGroup)
    const card = screen.getByRole('button', { name: /espn — 2 fontes/i })

    // Primeiro clique abre o popover, não reproduz.
    await user.click(card)
    expect(onPlay).not.toHaveBeenCalled()

    // Escolher a variante HD/fonte-b reproduz com a lista de variantes.
    await user.click(screen.getByRole('menuitem', { name: /fonte-b/i }))
    expect(onPlay).toHaveBeenCalledWith(multiGroup.variants[1], 'inline', multiGroup.variants)
  })

  it('aciona favorito, mpv e cópia de URL sem disparar reprodução inline', async () => {
    const user = userEvent.setup()
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    const { value, onPlay } = renderCard(singleGroup, { isFavorite: vi.fn().mockReturnValue(true) })

    await user.click(screen.getByRole('button', { name: /remover favorito/i }))
    expect(value.toggleFavorite).toHaveBeenCalledWith(singleGroup.primary)
    expect(onPlay).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: /abrir espn hd no mpv/i }))
    expect(onPlay).toHaveBeenCalledWith(singleGroup.primary, 'mpv', undefined)

    await user.click(screen.getByRole('button', { name: /copiar url de espn hd/i }))
    expect(writeText).toHaveBeenCalledWith(channel.url)
    expect(onPlay).toHaveBeenCalledTimes(1)
  })
})
