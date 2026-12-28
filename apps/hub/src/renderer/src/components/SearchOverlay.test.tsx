import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { makeAppContext } from '../../test/appContext'
import { fetchAddonCatalog, fetchChannelGroups, fetchVodMovies, fetchVodSeries, searchAddons } from '@/api/client'
import type { AddonItem } from '@/api/client'
import { channelToGroup } from '@/lib/groups'
import type { Channel, ChannelGroup, VodItem, VodSeries } from '@/types'
import SearchOverlay, { SEARCH_PAGE_SIZE } from './SearchOverlay'

vi.mock('@/api/client', () => ({
  fetchChannelGroups: vi.fn(),
  fetchVodMovies: vi.fn(),
  fetchVodSeries: vi.fn(),
  searchAddons: vi.fn(),
  fetchAddonCatalog: vi.fn(),
  // ADD-17: imagem `http` de lista sai pelo proxy do servidor.
  listImage: (url: string) => (url.startsWith('http://') ? `/api/logo-proxy?url=${encodeURIComponent(url)}` : url),
  apiBase: () => '',
}))

function groupsPage(groups: ChannelGroup[], total = groups.length) {
  return { ok: true, total, offset: 0, limit: SEARCH_PAGE_SIZE, groups }
}

const twoGroups = () => groupsPage([
  channelToGroup(channel('espn', 'ESPN HD')),
  channelToGroup(channel('sportv', 'SporTV 2')),
])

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
  const value = makeAppContext(overrides)
  const onClose = vi.fn()
  const onPlay = vi.fn()
  const onOpenSeries = vi.fn()
  const onOpenAddonTitle = vi.fn()
  render(
    <AppContext.Provider value={value}>
      <SearchOverlay onClose={onClose} onPlay={onPlay} onOpenSeries={onOpenSeries} onOpenAddonTitle={onOpenAddonTitle} />
    </AppContext.Provider>,
  )
  return { value, onClose, onPlay, onOpenSeries, onOpenAddonTitle }
}

describe('SearchOverlay', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    window.electron = undefined
    vi.mocked(fetchChannelGroups).mockResolvedValue(twoGroups())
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
    expect(fetchChannelGroups).toHaveBeenCalledWith({ q: 'sport', limit: 60, offset: 0 })

    // Sob contenção de CPU o findBy acima pode resolver antes de o useEffect
    // reinscrever o listener de teclado com `results` atual: o ArrowDown
    // cairia num closure com lista vazia (no-op) e o Enter tocaria o item
    // errado. Descarrega os efeitos pendentes e garante o foco no input
    // (o Enter é ignorado com foco fora dele) antes de simular as teclas.
    await act(async () => {})
    screen.getByLabelText(/buscar por canal/i).focus()

    fireEvent.keyDown(window, { key: 'ArrowDown' })
    fireEvent.keyDown(window, { key: 'Enter' })

    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'sportv' }), 'inline', undefined)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('abre abaixo da TitleBar, sem faixa vazia duplicada no desktop', () => {
    // A busca cobria a TitleBar e reservava 48 px para os controles da janela.
    // Desde que passou a abrir abaixo dela, a faixa ficou sobrando (BUGS.md).
    window.electron = { platform: 'linux' } as Window['electron']
    renderSearch()

    expect(screen.getByRole('dialog')).toHaveClass('top-[calc(var(--titlebar-height)+var(--safe-top))]')
    expect(screen.queryByTestId('native-titlebar-spacer')).not.toBeInTheDocument()
  })

  it('aciona favorito e mpv sem fechar por clique no item', async () => {
    const { value, onPlay, onClose } = renderSearch({ isFavorite: vi.fn().mockReturnValue(true) })

    fireEvent.change(screen.getByLabelText(/buscar por canal/i), { target: { value: 'espn' } })
    expect(
      await screen.findAllByRole('button', { name: /reproduzir espn hd/i }, { timeout: 3_000 }),
    ).not.toHaveLength(0)

    fireEvent.click(screen.getByRole('button', { name: /remover espn hd dos favoritos/i }))
    fireEvent.click(screen.getByRole('button', { name: /abrir espn hd no mpv/i }))

    expect(value.toggleFavorite).toHaveBeenCalledWith(expect.objectContaining({ key: 'espn' }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'espn' }), 'mpv', undefined)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('teclado: setas, Esc, Ctrl+Enter, IME, itens e vazio/erro', async () => {
    const scrollIntoView = vi.fn()
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { value: scrollIntoView, configurable: true })
    const { onClose, onPlay } = renderSearch({ mpvAvailable: false })
    const input = screen.getByLabelText(/buscar por canal/i)

    // Sem resultados as setas não fazem nada.
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    fireEvent.keyDown(window, { key: 'ArrowUp' })

    fireEvent.change(input, { target: { value: 'sp' } })
    await screen.findAllByRole('button', { name: /reproduzir sportv 2/i }, { timeout: 3_000 })
    await act(async () => {})
    input.focus()

    fireEvent.keyDown(window, { key: 'ArrowUp' })
    fireEvent.keyDown(window, { key: 'Process' })
    fireEvent.keyDown(input, { key: 'a' })
    fireEvent.keyDown(window, { key: 'Enter', ctrlKey: true })
    expect(onPlay).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'sportv' }), 'mpv', undefined)

    const item = screen.getByRole('button', { name: 'Reproduzir ESPN HD' })
    fireEvent.mouseEnter(item)
    // No uso real o item tem foco ao receber a tecla; sem isso o handler global
    // (foco no input) também tocaria o item ativo.
    item.focus()
    fireEvent.keyDown(item, { key: 'Enter', ctrlKey: true })
    expect(onPlay).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'espn' }), 'inline', undefined)
    fireEvent.keyDown(item, { key: ' ' })
    fireEvent.click(item)
    fireEvent.click(screen.getByRole('button', { name: /reproduzir espn hd no player interno/i }))
    expect(screen.queryByRole('button', { name: /no mpv/i })).not.toBeInTheDocument()

    // Busca vazia limpa; erro de rede também.
    fireEvent.change(input, { target: { value: ' ' } })
    vi.mocked(fetchChannelGroups).mockRejectedValueOnce(new Error('rede'))
    fireEvent.change(input, { target: { value: 'erro' } })
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 350)) })
    expect(screen.queryByRole('button', { name: /reproduzir espn hd$/i })).not.toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onClose).toHaveBeenCalled()
  })

  it('fecha ao clicar no fundo e prende o foco com Tab', () => {
    const { onClose } = renderSearch()
    const dialog = screen.getByRole('dialog')
    const input = screen.getByLabelText(/buscar por canal/i)
    ;(document.activeElement as HTMLElement | null)?.blur()
    fireEvent.keyDown(dialog, { key: 'Tab' })
    fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true })
    input.focus()
    fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true })
    fireEvent.keyDown(dialog, { key: 'Tab' })
    fireEvent.keyDown(dialog, { key: 'a' })
    fireEvent.click(dialog)
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

describe('SearchOverlay - COV-07: bordas', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    window.electron = undefined
    vi.mocked(fetchChannelGroups).mockResolvedValue(twoGroups())
  })

  async function typeAndWait(text: string) {
    fireEvent.change(screen.getByLabelText(/buscar por canal/i), { target: { value: text } })
    return screen.findByText('2 resultados.')
  }

  it('apagar a busca limpa os resultados sem pedir nada ao backend', async () => {
    renderSearch()
    await typeAndWait('sport')
    expect(fetchChannelGroups).toHaveBeenCalledTimes(1)
    fireEvent.change(screen.getByLabelText(/buscar por canal/i), { target: { value: '   ' } })
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 320)) })
    expect(fetchChannelGroups).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('ESPN HD')).not.toBeInTheDocument()
  })

  it('erro do backend esvazia a lista; resposta ok:false mantém a anterior', async () => {
    renderSearch()
    await typeAndWait('sport')
    vi.mocked(fetchChannelGroups).mockResolvedValueOnce({ ok: false } as never)
    fireEvent.change(screen.getByLabelText(/buscar por canal/i), { target: { value: 'sportv' } })
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 320)) })
    expect(screen.getAllByText(/SporTV/).length).toBeGreaterThan(0)

    vi.mocked(fetchChannelGroups).mockRejectedValueOnce(new Error('rede'))
    fireEvent.change(screen.getByLabelText(/buscar por canal/i), { target: { value: 'esp' } })
    expect(await screen.findByText('Nenhum resultado.')).toBeInTheDocument()
  })

  it('setas dão a volta na lista; Enter sem resultado não faz nada', async () => {
    const { onPlay } = renderSearch()
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    fireEvent.keyDown(window, { key: 'Enter' })
    expect(onPlay).not.toHaveBeenCalled()

    await typeAndWait('sport')
    const input = screen.getByLabelText(/buscar por canal/i)
    // Do primeiro, a seta para cima vai ao último.
    expect(input).toHaveFocus()
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reproduzir SporTV 2', exact: true })).toHaveAttribute('aria-current', 'true'))
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'sportv' }), 'inline', undefined)
  })

  it('durante composição de IME as teclas ficam com o IME', async () => {
    const { onClose } = renderSearch()
    const input = screen.getByLabelText(/buscar por canal/i)
    fireEvent.compositionStart(input)
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(onClose).not.toHaveBeenCalled()
    fireEvent.compositionEnd(input)
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('digitar letras no campo não aciona atalhos', async () => {
    const { onClose, onPlay } = renderSearch()
    fireEvent.keyDown(screen.getByLabelText(/buscar por canal/i), { key: 'a' })
    expect(onClose).not.toHaveBeenCalled()
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('clique no fundo fecha; clique dentro não', async () => {
    const { onClose } = renderSearch()
    fireEvent.click(screen.getByLabelText(/buscar por canal/i))
    expect(onClose).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('dialog'))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('espaço no resultado focado reproduz no player interno', async () => {
    const { onPlay } = renderSearch()
    await typeAndWait('sport')
    const item = document.getElementById('search-result-1') as HTMLElement
    fireEvent.keyDown(item, { key: ' ' })
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'sportv' }), 'inline', undefined)
  })

  it('Tab e Shift+Tab circulam dentro da busca', async () => {
    const rects = vi.spyOn(window.HTMLElement.prototype, 'getClientRects').mockImplementation(
      () => [{}] as unknown as DOMRectList,
    )
    try {
      renderSearch()
      await typeAndWait('sport')
      const dialog = screen.getByRole('dialog')
      const focusables = Array.from(dialog.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'))
        .filter(el => el.tabIndex >= 0)
      const first = focusables[0]
      const last = focusables[focusables.length - 1]
      expect(focusables.length).toBeGreaterThan(1)

      ;(document.activeElement as HTMLElement | null)?.blur()
      fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true })
      expect(document.activeElement).toBe(last)
      fireEvent.keyDown(dialog, { key: 'Tab' })
      expect(document.activeElement).toBe(first)
      fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true })
      expect(document.activeElement).toBe(last)
      // Tab fora das pontas segue o navegador.
      first.focus()
      fireEvent.keyDown(dialog, { key: 'Tab' })
      expect(document.activeElement).toBe(first)

      rects.mockImplementation(() => [] as unknown as DOMRectList)
      fireEvent.keyDown(dialog, { key: 'Tab' })
      expect(document.activeElement).toBe(dialog)
    } finally {
      rects.mockRestore()
    }
  })

  describe('no toque', () => {
    const matchMedia = window.matchMedia
    beforeEach(() => {
      Object.defineProperty(window, 'matchMedia', {
        configurable: true,
        value: (query: string) => ({
          matches: query === '(hover: none)', media: query, addEventListener: () => {}, removeEventListener: () => {},
        }),
      })
    })
    afterEach(() => {
      Object.defineProperty(window, 'matchMedia', { configurable: true, value: matchMedia })
    })

    it('o "buscar" do teclado virtual recolhe o teclado sem tocar o primeiro resultado', async () => {
      const { onPlay, onClose } = renderSearch()
      const input = screen.getByLabelText(/buscar por canal/i)
      expect(input).toHaveAttribute('enterkeyhint', 'search')
      expect(input).toHaveAttribute('autocapitalize', 'none')
      expect(input).toHaveAttribute('autocorrect', 'off')
      await typeAndWait('sport')
      expect(input).toHaveFocus()
      fireEvent.keyDown(input, { key: 'Enter' })
      expect(input).not.toHaveFocus()
      expect(onPlay).not.toHaveBeenCalled()
      expect(onClose).not.toHaveBeenCalled()
    })

    it('tocar na lista recolhe o teclado e o resultado ainda toca', async () => {
      const { onPlay } = renderSearch()
      const input = screen.getByLabelText(/buscar por canal/i)
      await typeAndWait('sport')
      const row = screen.getByRole('button', { name: 'Reproduzir ESPN HD' })
      fireEvent.touchStart(row)
      expect(input).not.toHaveFocus()
      fireEvent.click(row)
      expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'espn' }), 'inline', undefined)
    })
  })

  it('limpar apaga o texto, devolve o foco ao campo e mantém a busca aberta', async () => {
    const { onClose } = renderSearch()
    const input = screen.getByLabelText(/buscar por canal/i)
    expect(screen.queryByRole('button', { name: 'Limpar busca' })).not.toBeInTheDocument()
    await typeAndWait('sport')
    fireEvent.click(screen.getByRole('button', { name: 'Limpar busca' }))
    expect(input).toHaveValue('')
    expect(input).toHaveFocus()
    expect(onClose).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Reproduzir ESPN HD' })).not.toBeInTheDocument())
  })
})

describe('SearchOverlay - busca única', () => {
  const movie: VodItem = {
    id: 'm1', title: 'Filme Bom', year: 1968, country: 'US', language: 'en', genre: 'Terror',
    quality: 'FHD', logo: '', url: 'http://vod.test/m1.mp4', source: 'vod',
    meta: { poster_path: '/p.jpg' } as VodItem['meta'],
  }
  const series: VodSeries = {
    id: 's1', title: 'Série Boa', year: 2020, country: 'BR', language: 'pt', genre: 'Drama',
    logo: '', episode_count: 20, season_count: 2,
  }

  beforeEach(() => {
    vi.resetAllMocks()
    window.electron = undefined
    vi.mocked(fetchChannelGroups).mockResolvedValue(twoGroups())
    vi.mocked(fetchVodMovies).mockResolvedValue({ ok: true, available: true, total: 1, offset: 0, limit: 60, items: [movie] })
    vi.mocked(fetchVodSeries).mockResolvedValue({ ok: true, available: true, total: 1, offset: 0, limit: 60, items: [series] })
  })

  const input = () => screen.getByLabelText(/buscar por canal/i)

  it('canal com várias fontes vira uma linha só e toca com as fontes do grupo', async () => {
    const base = channelToGroup(channel('ufc-a', 'UFC'))
    const second = { ...base.primary, id: 'ufc-b', quality: 'SD' as const }
    const group: ChannelGroup = {
      ...base, key: 'ufc', country: 'BR', variant_count: 2, variants: [base.primary, second],
    }
    vi.mocked(fetchChannelGroups).mockResolvedValue(groupsPage([group]))
    const { onPlay } = renderSearch()
    fireEvent.change(input(), { target: { value: 'ufc' } })

    const rows = await screen.findAllByRole('button', { name: 'Reproduzir UFC, Brasil' }, { timeout: 3_000 })
    expect(rows).toHaveLength(1)
    expect(screen.getByText('2 fontes')).toBeInTheDocument()
    expect(screen.getByTitle('Brasil')).toHaveTextContent('BR')
    fireEvent.click(rows[0])

    expect(onPlay).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'ufc-a', card_name: 'UFC' }),
      'inline',
      [expect.objectContaining({ id: 'ufc-a' }), expect.objectContaining({ id: 'ufc-b' })],
    )
  })

  it.each([
    ['Animes', 'anime'], ['Doramas', 'dorama'], ['Novelas', 'novela'],
    ['Novelinhas', 'novelinha'], ['Desenhos', 'desenho'],
  ])('%s combina filmes e séries da seção e limpa ambos ao voltar ao vivo', async (label, section) => {
    renderSearch()
    fireEvent.change(input(), { target: { value: 'bo' } })
    fireEvent.click(screen.getByRole('button', { name: label }))
    expect(await screen.findByRole('button', { name: 'Abrir Série Boa' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reproduzir Filme Bom' })).toBeInTheDocument()
    expect(fetchVodMovies).toHaveBeenCalledWith({ q: 'bo', section, limit: 60, offset: 0 })
    expect(fetchVodSeries).toHaveBeenCalledWith({ q: 'bo', section, limit: 59, offset: 0 })
    fireEvent.click(screen.getByRole('button', { name: 'Ao vivo' }))
    expect(await screen.findByRole('button', { name: 'Reproduzir ESPN HD' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Abrir Série Boa' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reproduzir Filme Bom' })).not.toBeInTheDocument()
  })

  it('o escopo Filmes busca no catálogo VOD e toca o filme', async () => {
    const { onPlay, onClose } = renderSearch()
    fireEvent.change(input(), { target: { value: 'bom' } })
    await screen.findByText('2 resultados.', undefined, { timeout: 3_000 })

    fireEvent.click(screen.getByRole('button', { name: 'Filmes' }))
    expect(screen.getByRole('button', { name: 'Filmes' })).toHaveAttribute('aria-pressed', 'true')
    const row = await screen.findByRole('button', { name: 'Reproduzir Filme Bom' })
    expect(fetchVodMovies).toHaveBeenCalledWith({ q: 'bom', limit: 60, offset: 0 })
    expect(screen.getByText('1968 · Terror · Estados Unidos')).toBeInTheDocument()
    // O título do filme quebra em duas linhas e traz o nome inteiro: cortado
    // numa só, dois títulos que diferem no fim ficavam iguais na tela.
    const title = row.querySelector('[title="Filme Bom"]')
    expect(title).toHaveClass('line-clamp-2')
    expect(title).not.toHaveClass('truncate')
    // Sem coração: favorito é de canal.
    expect(screen.queryByRole('button', { name: /favoritos/i })).not.toBeInTheDocument()

    fireEvent.click(row)
    expect(onPlay).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'm1', catalog: expect.objectContaining({ kind: 'movie' }) }),
      'inline',
    )
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('o escopo Séries abre a série no Cinema em vez de tocar', async () => {
    const { onPlay, onOpenSeries, onClose } = renderSearch()
    fireEvent.click(screen.getByRole('button', { name: 'Séries' }))
    expect(input()).toHaveAttribute('placeholder', 'Buscar séries')
    fireEvent.change(input(), { target: { value: 'boa' } })

    const row = await screen.findByRole('button', { name: 'Abrir Série Boa' }, { timeout: 3_000 })
    expect(screen.getByText('2020 · Drama · Brasil · 2 temp. · 20 ep.')).toBeInTheDocument()
    row.focus()
    fireEvent.keyDown(row, { key: 'Enter', ctrlKey: true })

    expect(onOpenSeries).toHaveBeenCalledWith(series)
    expect(onPlay).not.toHaveBeenCalled()
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('catálogo VOD indisponível limpa a lista anterior e trocar para o mesmo escopo não busca de novo', async () => {
    vi.mocked(fetchVodMovies).mockResolvedValue({ ok: true, available: false, total: 0, offset: 0, limit: 60, items: [] })
    renderSearch()
    fireEvent.change(input(), { target: { value: 'sport' } })
    await screen.findByText('2 resultados.', undefined, { timeout: 3_000 })

    fireEvent.click(screen.getByRole('button', { name: 'Ao vivo' }))
    expect(fetchChannelGroups).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Filmes' }))
    await waitFor(() => expect(fetchVodMovies).toHaveBeenCalledTimes(1))
    await act(async () => {})
    expect(screen.queryByRole('button', { name: 'Reproduzir ESPN HD' })).not.toBeInTheDocument()
  })

  it('"Carregar mais" pede a página seguinte e junta sem repetir', async () => {
    const first = [channelToGroup(channel('a', 'Canal A')), channelToGroup(channel('b', 'Canal B'))]
    vi.mocked(fetchChannelGroups)
      .mockResolvedValueOnce(groupsPage(first, 4))
      .mockResolvedValueOnce(groupsPage([channelToGroup(channel('b', 'Canal B')), channelToGroup(channel('c', 'Canal C'))], 6))
      .mockResolvedValueOnce(groupsPage([], 6))
    renderSearch()
    fireEvent.change(input(), { target: { value: 'canal' } })
    expect(await screen.findByText('2 de 4 resultados.', undefined, { timeout: 3_000 })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Carregar mais' }))
    expect(await screen.findByRole('button', { name: 'Reproduzir Canal C' })).toBeInTheDocument()
    expect(fetchChannelGroups).toHaveBeenLastCalledWith({ q: 'canal', limit: 60, offset: 2 })
    expect(screen.getAllByRole('button', { name: /^Reproduzir Canal [ABC]$/ })).toHaveLength(3)

    // Página vazia: o total encolheu e o botão some.
    fireEvent.click(screen.getByRole('button', { name: 'Carregar mais' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Carregar mais' })).not.toBeInTheDocument())
  })

  it('erro ao carregar mais mantém a lista em tela', async () => {
    vi.mocked(fetchChannelGroups)
      .mockResolvedValueOnce(groupsPage([channelToGroup(channel('a', 'Canal A'))], 3))
      .mockRejectedValueOnce(new Error('rede'))
    renderSearch()
    fireEvent.change(input(), { target: { value: 'canal' } })
    await screen.findByText('1 de 3 resultados.', undefined, { timeout: 3_000 })
    fireEvent.click(screen.getByRole('button', { name: 'Carregar mais' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Carregar mais' })).toBeEnabled())
    expect(screen.getByRole('button', { name: 'Reproduzir Canal A' })).toBeInTheDocument()
  })

  it('com o teclado virtual aberto a busca cobre a tela e recua só o conteúdo', () => {
    const listeners = new Map<string, () => void>()
    const viewport = {
      height: 400, offsetTop: 20,
      addEventListener: (name: string, fn: () => void) => { listeners.set(name, fn) },
      removeEventListener: (name: string) => { listeners.delete(name) },
    }
    Object.defineProperty(window, 'visualViewport', { configurable: true, value: viewport })
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 800 })
    try {
      const { unmount } = render(
        <AppContext.Provider value={makeAppContext()}>
          <SearchOverlay onClose={() => {}} onPlay={() => {}} />
        </AppContext.Provider>,
      )
      const dialog = screen.getByRole('dialog')
      expect(dialog).toHaveAttribute('data-keyboard', 'open')
      // O painel não encolhe (a página de baixo aparecia na faixa que sobrava
      // acima do teclado no Safari do iOS): a lista é que recua.
      expect(dialog.style.bottom).toBe('')
      expect(dialog.style.paddingBottom).toBe('380px')
      expect(dialog.style.top).toContain('20px')

      viewport.height = 800
      viewport.offsetTop = 0
      act(() => listeners.get('resize')?.())
      expect(dialog).not.toHaveAttribute('data-keyboard')
      expect(dialog.style.paddingBottom).toBe('')
      unmount()
      expect(listeners.size).toBe(0)
    } finally {
      Object.defineProperty(window, 'visualViewport', { configurable: true, value: undefined })
    }
  })
})

describe('SearchOverlay - busca nos addons', () => {
  function addonItem(id: string, type: string, name: string, changes: Partial<AddonItem> = {}): AddonItem {
    return { id, type, name, poster: '', poster_shape: 'poster', background: '', release_info: '', genres: [], description: '', imdb_rating: '', runtime: '', ...changes }
  }
  const matrix = addonItem('tt0133093', 'movie', 'The Matrix', { release_info: '1999', genres: ['Ação', 'Ficção'], poster: 'https://img.exemplo.invalid/matrix.jpg' })
  const matrixTmdb = addonItem('tmdb:603', 'movie', 'Matrix', { poster: 'http://painel.exemplo.invalid/matrix.jpg' })
  const show = addonItem('tt0903747', 'series', 'Série dos Addons', { release_info: '2008-2013' })
  const anime = addonItem('kitsu:1', 'anime', 'Anime dos Addons')
  const channel = addonItem('lista:x:tv:1', 'tv', 'Canal dos Addons')
  const rows = [
    { addon: 'com.linvo.cinemeta', addon_name: 'Cinemeta', type: 'movie', id: 'top', name: 'Popular', items: [matrix] },
    // A mesma busca em outra fileira do mesmo addon repete o título.
    { addon: 'com.linvo.cinemeta', addon_name: 'Cinemeta', type: 'movie', id: 'year', name: 'Por ano', items: [matrix] },
    { addon: 'tmdb-addon', addon_name: 'The Movie Database Addon', type: 'movie', id: 'tmdb.top', name: 'Em alta', items: [matrixTmdb, { ...matrix }] },
    { addon: 'com.linvo.cinemeta', addon_name: 'Cinemeta', type: 'series', id: 'top', name: 'Popular', items: [show] },
    { addon: 'community.anime.kitsu', addon_name: 'Anime Kitsu', type: 'anime', id: 'kitsu', name: 'Kitsu', items: [anime] },
    { addon: 'lista.x', addon_name: 'Minha lista', type: 'tv', id: 'canais', name: 'Canais', items: [channel] },
  ]
  const empty = { ok: true, available: true, total: 0, offset: 0, limit: 60, items: [] }

  beforeEach(() => {
    vi.resetAllMocks()
    window.electron = undefined
    vi.mocked(fetchChannelGroups).mockResolvedValue(groupsPage([]))
    vi.mocked(fetchVodMovies).mockResolvedValue(empty)
    vi.mocked(fetchVodSeries).mockResolvedValue(empty)
    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows })
  })

  const input = () => screen.getByLabelText(/buscar por canal/i)
  const section = () => screen.getByRole('region', { name: 'Resultados dos seus addons' })
  const names = () => [...section().querySelectorAll('[role="button"]')].map(node => node.getAttribute('aria-label'))

  it('mostra cada título achado nos addons, com o addon de onde veio', async () => {
    const { onOpenAddonTitle, onPlay, onClose } = renderSearch()
    fireEvent.click(screen.getByRole('button', { name: 'Filmes' }))
    fireEvent.change(input(), { target: { value: ' matrix ' } })

    await screen.findByRole('button', { name: 'Abrir The Matrix, do addon Cinemeta' }, { timeout: 3_000 })
    expect(searchAddons).toHaveBeenCalledWith('matrix')
    // O mesmo título em dois addons aparece nos dois; repetido dentro do
    // mesmo addon, uma vez só. Série, anime e canal ficam nos outros escopos.
    expect(names()).toEqual([
      'Abrir The Matrix, do addon Cinemeta',
      'Abrir Matrix, do addon The Movie Database Addon',
      'Abrir The Matrix, do addon The Movie Database Addon',
    ])
    expect(screen.getByText('3 nos seus addons.')).toBeInTheDocument()
    const first = screen.getByRole('button', { name: 'Abrir The Matrix, do addon Cinemeta' })
    expect(first).toHaveTextContent('Filme · 1999 · Ação')
    // O selo diz o addon; a fileira que achou o título fica na dica.
    expect(first.querySelector('[title="Cinemeta · Popular"]')).toHaveTextContent('Cinemeta')
    // Capa https direta; capa http pelo proxy de imagens do servidor.
    expect(first.querySelector('img')).toHaveAttribute('src', 'https://img.exemplo.invalid/matrix.jpg')
    expect(screen.getByRole('button', { name: 'Abrir Matrix, do addon The Movie Database Addon' }).querySelector('img'))
      .toHaveAttribute('src', '/api/logo-proxy?url=http%3A%2F%2Fpainel.exemplo.invalid%2Fmatrix.jpg')

    // Em tela estreita o nome do addon abre a linha de baixo, no lugar do selo.
    expect(first).toHaveTextContent('Cinemeta · Filme · 1999 · Ação')
    // Capa que não carrega vira a inicial do título.
    fireEvent.error(first.querySelector('img')!)
    expect(first.querySelector('img')).toBeNull()
    expect(first).toHaveTextContent(/^T/)

    // Título de addon não toca direto: abre a ficha no Cinema.
    fireEvent.click(first)
    expect(onOpenAddonTitle).toHaveBeenCalledWith(matrix)
    expect(onPlay).not.toHaveBeenCalled()
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('trocar de escopo filtra o que os addons já acharam, sem perguntar de novo', async () => {
    renderSearch()
    fireEvent.change(input(), { target: { value: 'addons' } })
    // Ao vivo: só o canal, e sem capa fica a inicial do nome.
    const live = await screen.findByRole('button', { name: 'Abrir Canal dos Addons, do addon Minha lista' }, { timeout: 3_000 })
    expect(live).toHaveTextContent('Canal')
    expect(live.querySelector('img')).toBeNull()
    expect(names()).toHaveLength(1)

    fireEvent.click(screen.getByRole('button', { name: 'Séries' }))
    expect(names()).toEqual(['Abrir Série dos Addons, do addon Cinemeta'])
    fireEvent.click(screen.getByRole('button', { name: 'Animes' }))
    expect(names()).toEqual(['Abrir Anime dos Addons, do addon Anime Kitsu'])
    expect(fetchVodMovies).toHaveBeenCalledWith(expect.objectContaining({ section: 'anime' }))
    expect(screen.getByRole('button', { name: 'Abrir Anime dos Addons, do addon Anime Kitsu' })).toHaveTextContent('Anime')
    fireEvent.click(screen.getByRole('button', { name: 'Filmes' }))
    expect(names()).toHaveLength(3)
    expect(searchAddons).toHaveBeenCalledTimes(1)
  })

  it.each(['catálogo', 'addons'])('navega quando %s responde primeiro', async primeiro => {
    let liberar!: () => void
    const espera = new Promise<void>(resolve => { liberar = resolve })
    vi.mocked(searchAddons).mockImplementation(async () => {
      if (primeiro === 'catálogo') await espera
      return { ok: true, rows }
    })
    vi.mocked(fetchVodMovies).mockImplementation(async () => {
      if (primeiro === 'addons') await espera
      return empty
    })
    const { onOpenAddonTitle } = renderSearch()
    fireEvent.click(screen.getByRole('button', { name: 'Filmes' }))
    fireEvent.change(input(), { target: { value: 'matrix' } })
    await waitFor(() => expect(searchAddons).toHaveBeenCalledWith('matrix'))
    await act(async () => liberar())
    await screen.findByRole('region', { name: 'Resultados dos seus addons' })
    act(() => input().focus())
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(section().querySelector('[aria-current="true"]')).toHaveAccessibleName(/The Movie Database Addon/)
    fireEvent.keyDown(input(), { key: 'Enter' })
    expect(onOpenAddonTitle).toHaveBeenCalledWith(matrixTmdb)
  })

  it('ADD-24: nomeia o addon que demorou, no escopo dele, e junta o que chegar', async () => {
    const miss = {
      addon: 'org.exemplo.lento', addon_name: 'Addon Lento', status: 'timeout', reason: 'demorou a responder', pending: true,
      catalogs: [{ type: 'movie', id: 'filmes', name: 'Filmes', section: 'movie' }],
    }
    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows, unanswered: [miss] })
    renderSearch()
    fireEvent.change(input(), { target: { value: 'matrix' } })
    await screen.findByRole('button', { name: /^Abrir Canal dos Addons/ }, { timeout: 3_000 })
    expect(screen.queryByText(/demorou a responder/)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Filmes' }))
    expect(screen.getByText('Addon Lento: demorou a responder')).toBeInTheDocument()

    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [{ ...matrix, name: 'Matrix atrasado' }] })
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    await screen.findByRole('button', { name: 'Abrir Matrix atrasado, do addon Addon Lento' })
    expect(names()).toHaveLength(4)
    expect(searchAddons).toHaveBeenCalledTimes(1)
    expect(screen.queryByText(/demorou a responder/)).not.toBeInTheDocument()
  })

  it('ADD-24: a nova tentativa que chega depois de outra busca é descartada', async () => {
    const miss = {
      addon: 'org.exemplo.lento', addon_name: 'Addon Lento', status: 'timeout', reason: 'demorou a responder', pending: true,
      catalogs: [{ type: 'tv', id: 'canais', name: 'Canais', section: 'live' }],
    }
    vi.mocked(searchAddons).mockResolvedValueOnce({ ok: true, rows: [], unanswered: [miss] })
    renderSearch()
    fireEvent.change(input(), { target: { value: 'antiga' } })
    let answer!: (value: { ok: boolean; items: AddonItem[] }) => void
    vi.mocked(fetchAddonCatalog).mockReturnValue(new Promise(resolve => { answer = resolve }))
    fireEvent.click(await screen.findByRole('button', { name: 'Tentar de novo' }, { timeout: 3_000 }))
    fireEvent.change(input(), { target: { value: 'nova' } })
    await screen.findByRole('button', { name: /^Abrir Canal dos Addons/ }, { timeout: 3_000 })
    await act(async () => answer({ ok: true, items: [{ ...channel, name: 'Canal velho' }] }))
    expect(names()).toEqual(['Abrir Canal dos Addons, do addon Minha lista'])
  })

  it('junta catálogo e addons: contagem com atalho e as setas percorrem os dois', async () => {
    vi.mocked(fetchVodMovies).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60,
      items: [{ id: 'm1', title: 'Matrix do catálogo', year: 1999, country: 'US', language: 'en', genre: 'Ação', quality: 'FHD', logo: '', url: 'http://vod.test/m1.mp4', source: 'vod' }],
    })
    const scrolled: string[] = []
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
      value: function scroll(this: HTMLElement) { scrolled.push(this.id) },
      configurable: true,
    })
    const { onOpenAddonTitle, onPlay } = renderSearch()
    fireEvent.click(screen.getByRole('button', { name: 'Filmes' }))
    fireEvent.change(input(), { target: { value: 'matrix' } })

    await screen.findByText('1 resultado, 3 nos seus addons.', undefined, { timeout: 3_000 })
    // O catálogo próprio vem antes da seção dos addons.
    const own = screen.getByRole('button', { name: 'Reproduzir Matrix do catálogo' })
    expect(own.compareDocumentPosition(section()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '3 nos seus addons' }))
    expect(scrolled).toContain('search-addon-results')

    // Enter pertence ao campo de busca quando o foco volta do atalho.
    act(() => input().focus())
    expect(input()).toHaveFocus()
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    await waitFor(() => expect(section().querySelector('[aria-current="true"]'))
      .toHaveAccessibleName(/The Movie Database Addon/))
    fireEvent.keyDown(input(), { key: 'Enter' })
    expect(onOpenAddonTitle).toHaveBeenCalledWith(matrixTmdb)
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('enquanto os addons respondem avisa que está perguntando; sem nada, diz que não achou', async () => {
    let release: (value: { ok: boolean; rows: never[] }) => void = () => undefined
    vi.mocked(searchAddons).mockReturnValue(new Promise(resolve => { release = resolve }))
    renderSearch()
    fireEvent.click(screen.getByRole('button', { name: 'Filmes' }))
    fireEvent.change(input(), { target: { value: 'nada' } })

    expect(await screen.findByText('Perguntando aos addons…', undefined, { timeout: 3_000 })).toBeInTheDocument()
    // Ainda perguntando: não afirma que não há nada.
    expect(screen.queryByText(/nada encontrado/i)).not.toBeInTheDocument()
    await act(async () => { release({ ok: true, rows: [] }) })
    expect(await screen.findByText('Nada encontrado para "nada" em Filmes')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Resultados dos seus addons' })).not.toBeInTheDocument()
  })

  it('uma letra só não vai aos addons; falha ou resposta recusada deixam só o catálogo', async () => {
    renderSearch()
    fireEvent.change(input(), { target: { value: 'a' } })
    await waitFor(() => expect(fetchChannelGroups).toHaveBeenCalled(), { timeout: 3_000 })
    expect(searchAddons).not.toHaveBeenCalled()

    vi.mocked(searchAddons).mockRejectedValueOnce(new Error('HTTP 500'))
    fireEvent.change(input(), { target: { value: 'matrix' } })
    await waitFor(() => expect(searchAddons).toHaveBeenCalledWith('matrix'), { timeout: 3_000 })
    expect(await screen.findByText('Nada encontrado para "matrix" em Ao vivo')).toBeInTheDocument()

    vi.mocked(searchAddons).mockResolvedValueOnce({ ok: false, rows })
    fireEvent.change(input(), { target: { value: 'matrix 2' } })
    await waitFor(() => expect(searchAddons).toHaveBeenCalledTimes(2), { timeout: 3_000 })
    expect(await screen.findByText('Nada encontrado para "matrix 2" em Ao vivo')).toBeInTheDocument()

    // Apagar o texto limpa também o que veio dos addons.
    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows })
    fireEvent.change(input(), { target: { value: 'addons' } })
    await screen.findByRole('button', { name: /Canal dos Addons/ }, { timeout: 3_000 })
    fireEvent.change(input(), { target: { value: '' } })
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Resultados dos seus addons' })).not.toBeInTheDocument(), { timeout: 3_000 })
  })

  it('resposta antiga dos addons não passa por cima da busca mais nova', async () => {
    const pending: ((value: { ok: boolean; rows: typeof rows }) => void)[] = []
    vi.mocked(searchAddons).mockImplementation(() => new Promise(resolve => { pending.push(resolve) }))
    renderSearch()
    fireEvent.click(screen.getByRole('button', { name: 'Séries' }))
    fireEvent.change(input(), { target: { value: 'primeira' } })
    await waitFor(() => expect(pending).toHaveLength(1), { timeout: 3_000 })
    fireEvent.change(input(), { target: { value: 'segunda' } })
    await waitFor(() => expect(pending).toHaveLength(2), { timeout: 3_000 })

    await act(async () => { pending[1]({ ok: true, rows: [rows[3]] }) })
    expect(names()).toEqual(['Abrir Série dos Addons, do addon Cinemeta'])
    await act(async () => { pending[0]({ ok: true, rows: [rows[4]] }) })
    expect(names()).toEqual(['Abrir Série dos Addons, do addon Cinemeta'])
  })
})
