import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import { channelToGroup } from '@/lib/groups'
import ChannelCard from './ChannelCard'
import { prefetchProbe } from '@/lib/streamProbe'
import { fetchGuide } from '@/api/client'
import { resetGuideCache } from '@/lib/guide'

vi.mock('@/lib/streamProbe', () => ({ prefetchProbe: vi.fn() }))
vi.mock('@/api/client', () => ({ fetchGuide: vi.fn(), apiBase: () => '' }))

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

function renderCard(group: ChannelGroup = singleGroup, overrides = {}, hideGroup?: string) {
  const value = {
    favorites: [],
    favoriteEntries: [],
    isFavorite: vi.fn().mockReturnValue(false),
    toggleFavorite: vi.fn(),
    importFavorites: vi.fn(),
    history: [],
    pushHistory: vi.fn(),
    removeHistory: vi.fn(),
    clearHistory: vi.fn(),
    continueWatching: [],
    vodProgressFor: vi.fn(),
    saveVodProgress: vi.fn(),
    nowPlaying: null,
    mpvAvailable: true,
    ...overrides,
  }
  const onPlay = vi.fn()
  render(
    <AppContext.Provider value={value}>
      <ChannelCard group={group} onPlay={onPlay} hideGroup={hideGroup} />
    </AppContext.Provider>,
  )
  return { value, onPlay }
}

beforeEach(() => {
  vi.mocked(fetchGuide).mockReset()
  vi.mocked(fetchGuide).mockResolvedValue({ ok: true, ready: true, guide: {} })
  vi.mocked(prefetchProbe).mockReset()
  resetGuideCache()
})

// O card entrega ao player as fontes com o nome do card (``card_name``).
const named = (group: ChannelGroup, variant: ChannelVariant) => ({ ...variant, card_name: group.display_name })
const namedAll = (group: ChannelGroup) => group.variants.map(variant => named(group, variant))

describe('ChannelCard', () => {
  it('grupo com 1 variante reproduz direto por clique e teclado', async () => {
    const user = userEvent.setup()
    const { onPlay } = renderCard()
    const card = screen.getByRole('button', { name: /assistir espn hd/i })

    await user.click(card)
    expect(onPlay).toHaveBeenLastCalledWith(named(singleGroup, singleGroup.primary), 'inline', undefined)

    card.focus()
    await user.keyboard('{Enter}')
    await user.keyboard(' ')
    expect(onPlay).toHaveBeenCalledTimes(3)
  })

  it('a camada do ícone de play não intercepta o toque no coração', () => {
    // Ela cobre a capa inteira e vem depois do botão: recebendo o ponteiro,
    // o toque no coração abria o player em vez de favoritar.
    renderCard(singleGroup)
    const hint = document.querySelector('[data-play-hint]')
    expect(hint).toHaveClass('pointer-events-none', 'touch-hide')
    expect(screen.getByRole('button', { name: 'Adicionar favorito' })).toHaveClass('z-10')
  })

  it('mostra a sigla do país, sem emoji, quando o grupo tem origem detectada', () => {
    renderCard({ ...singleGroup, country: 'BR' })

    expect(screen.getByLabelText('Brasil')).toHaveTextContent(/^BR$/)
  })

  it('grupo com várias variantes toca a melhor fonte e troca pelo botão Fontes', async () => {
    const user = userEvent.setup()
    const { onPlay } = renderCard(multiGroup)
    const card = screen.getByRole('button', { name: /assistir espn — 2 fontes/i })

    // Um clique toca a primária com a lista de variantes para o player.
    await user.click(card)
    expect(onPlay).toHaveBeenLastCalledWith(named(multiGroup, multiGroup.primary), 'inline', namedAll(multiGroup))

    await user.click(screen.getByRole('button', { name: /escolher fonte de espn/i }))
    await user.click(screen.getByRole('menuitem', { name: /Fonte B/ }))
    expect(onPlay).toHaveBeenLastCalledWith(named(multiGroup, multiGroup.variants[1]), 'inline', namedAll(multiGroup))
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /escolher fonte de espn/i }))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /escolher fonte de espn/i }))
    await user.click(screen.getByRole('button', { name: /fechar seletor/i }))
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /escolher fonte de espn/i }))
    await user.click(screen.getByRole('button', { name: /abrir melhor fonte no mpv/i }))
    expect(onPlay).toHaveBeenLastCalledWith(named(multiGroup, multiGroup.primary), 'mpv', namedAll(multiGroup))
    await user.click(screen.getByRole('button', { name: /escolher fonte de espn/i }))
    await user.click(document.body)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('numera fontes com o mesmo nome no seletor', async () => {
    const user = userEvent.setup()
    const same = {
      ...multiGroup,
      variants: multiGroup.variants.map(v => ({ ...v, source: 'igual' })),
    }
    renderCard(same, { nowPlaying: same.variants[1] })
    await user.click(screen.getByRole('button', { name: /escolher fonte de espn/i }))
    expect(screen.getByRole('menuitem', { name: /fonte 1 · igual/i })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: /fonte 2 · igual\s*on/i })).toBeInTheDocument()
  })

  it('antecipa o probe no hover e cancela ao sair', () => {
    vi.useFakeTimers()
    try {
      renderCard()
      const card = screen.getByRole('button', { name: /assistir espn hd/i })
      fireEvent.mouseEnter(card)
      fireEvent.mouseLeave(card)
      vi.advanceTimersByTime(500)
      expect(prefetchProbe).not.toHaveBeenCalled()
      fireEvent.focus(card)
      fireEvent.mouseEnter(card)
      vi.advanceTimersByTime(300)
      expect(prefetchProbe).toHaveBeenCalledTimes(1)
      expect(prefetchProbe).toHaveBeenCalledWith(singleGroup.primary)
      fireEvent.blur(card)
    } finally {
      vi.useRealTimers()
    }
  })

  it('mostra o programa atual e esconde grupo redundante e bandeira do título', async () => {
    vi.mocked(fetchGuide).mockResolvedValue({
      ok: true,
      ready: true,
      guide: { espn: { now: { title: 'SportsCenter', start: 0, stop: Date.now() / 1000 + 600 } } },
    })
    renderCard({ ...singleGroup, display_name: 'ESPN HD 🇧🇷', country: 'BR' }, {}, 'Esportes')
    expect(screen.getByRole('button', { name: 'Assistir ESPN HD, Brasil' })).toBeInTheDocument()
    expect(screen.queryByText('Esportes')).not.toBeInTheDocument()
    expect(await screen.findByText('SportsCenter')).toBeInTheDocument()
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
    expect(value.toggleFavorite).toHaveBeenCalledWith(singleGroup)
    expect(onPlay).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: /abrir espn hd no mpv/i }))
    expect(onPlay).toHaveBeenCalledWith(
      { ...singleGroup.primary, card_name: singleGroup.display_name }, 'mpv', undefined,
    )

    await user.click(screen.getByRole('button', { name: /copiar url de espn hd/i }))
    expect(writeText).toHaveBeenCalledWith(channel.url)
    expect(onPlay).toHaveBeenCalledTimes(1)
  })
})
