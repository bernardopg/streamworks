import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { fetchChannels } from '@/api/client'
import type { Channel } from '@/types'
import SearchOverlay from './SearchOverlay'

vi.mock('@/api/client', () => ({
  fetchChannels: vi.fn(),
}))

function channel(id: string, title: string): Channel {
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

function renderSearch(overrides = {}) {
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
  const onClose = vi.fn()
  const onPlay = vi.fn()
  render(
    <AppContext.Provider value={value}>
      <SearchOverlay onClose={onClose} onPlay={onPlay} />
    </AppContext.Provider>,
  )
  return { value, onClose, onPlay }
}

describe('SearchOverlay', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    window.electron = undefined
    vi.mocked(fetchChannels).mockResolvedValue({
      ok: true,
      total: 2,
      offset: 0,
      limit: 60,
      channels: [channel('espn', 'ESPN HD'), channel('sportv', 'SporTV 2')],
    })
  })

  it('busca com debounce e reproduz o resultado ativo pelo teclado', async () => {
    const { onClose, onPlay } = renderSearch()

    fireEvent.change(screen.getByLabelText(/buscar por canal/i), { target: { value: 'sport' } })

    // O debounce real é 280 ms. O timeout implícito do Testing Library (1 s)
    // ficava curto quando os 35 arquivos da suíte disputavam CPU: o teste
    // falhava antes de a Promise mockada poder renderizar, mas passava isolado.
    // Não usamos fake timers porque isso muda o agendamento de microtasks da
    // busca; esperamos o resultado acessível que o usuário também observa.
    expect(
      await screen.findAllByRole('button', { name: /reproduzir sportv 2/i }, { timeout: 3_000 }),
    ).not.toHaveLength(0)
    expect(fetchChannels).toHaveBeenCalledWith({ q: 'sport', limit: 60 })

    // Sob contenção de CPU o findBy acima pode resolver antes de o useEffect
    // reinscrever o listener de teclado com `results` atual: o ArrowDown
    // cairia num closure com lista vazia (no-op) e o Enter tocaria o item
    // errado. Descarrega os efeitos pendentes e garante o foco no input
    // (o Enter é ignorado com foco fora dele) antes de simular as teclas.
    await act(async () => {})
    screen.getByLabelText(/buscar por canal/i).focus()

    fireEvent.keyDown(window, { key: 'ArrowDown' })
    fireEvent.keyDown(window, { key: 'Enter' })

    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'sportv' }), 'inline')
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('reserva uma faixa acima da busca para os controles nativos do desktop', () => {
    window.electron = { platform: 'linux' } as Window['electron']
    renderSearch()

    expect(screen.getByTestId('native-titlebar-spacer')).toHaveClass('h-12')
  })

  it('aciona favorito e mpv sem fechar por clique no item', async () => {
    const { value, onPlay, onClose } = renderSearch({ isFavorite: vi.fn().mockReturnValue(true) })

    fireEvent.change(screen.getByLabelText(/buscar por canal/i), { target: { value: 'espn' } })
    expect(
      await screen.findAllByRole('button', { name: /reproduzir espn hd/i }, { timeout: 3_000 }),
    ).not.toHaveLength(0)

    fireEvent.click(screen.getByRole('button', { name: /remover espn hd dos favoritos/i }))
    fireEvent.click(screen.getByRole('button', { name: /abrir espn hd no mpv/i }))

    expect(value.toggleFavorite).toHaveBeenCalledWith(expect.objectContaining({ id: 'espn' }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'espn' }), 'mpv')
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
