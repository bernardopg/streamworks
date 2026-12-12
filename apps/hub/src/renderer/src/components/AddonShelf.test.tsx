import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddonCatalog, fetchAddonCatalogs, fetchAddonMeta, searchAddons } from '@/api/client'
import type { AddonCatalogRow, AddonItem } from '@/api/client'
import AddonShelf, { airedAt } from './AddonShelf'

vi.mock('@/api/client', () => ({
  fetchAddonCatalogs: vi.fn(),
  fetchAddonCatalog: vi.fn(),
  fetchAddonMeta: vi.fn(),
  searchAddons: vi.fn(),
  // ADD-17: imagem `http` de lista sai pelo proxy do servidor.
  listImage: (url: string) => (url.startsWith('http://') ? `/api/logo-proxy?url=${encodeURIComponent(url)}` : url),
}))

// A lista de fontes tem teste próprio (AddonSources.test.tsx).
vi.mock('./AddonSources', () => ({
  default: (props: { type: string; id: string; title: { name: string; kind: string }; onPlay: (channel: unknown) => void }) => (
    <div data-testid="addon-sources" data-type={props.type} data-id={props.id} data-title={`${props.title.name}|${props.title.kind}`}>
      <button onClick={() => props.onPlay({ id: 'stub' })}>stub fonte</button>
    </div>
  ),
}))

const row: AddonCatalogRow = {
  addon: 'org.exemplo.um',
  addon_name: 'Addon Um',
  type: 'movie',
  id: 'destaques',
  name: 'Destaques',
  search: true,
  search_only: false,
  genres: [],
  paged: true,
}

const item: AddonItem = {
  id: 'sx:1',
  type: 'movie',
  name: 'Filme <i>Um</i>',
  poster: 'https://img.exemplo.invalid/um.jpg',
  poster_shape: 'poster',
  background: '',
  release_info: '2024',
  genres: ['Drama'],
  description: 'Sinopse\ncom duas linhas',
  imdb_rating: '7.5',
  runtime: '',
}

function ready(...catalogs: AddonCatalogRow[]) {
  vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs })
  vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [item], has_more: false })
  vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: false, meta: null })
}

describe('AddonShelf', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('não aparece sem addons nem quando o servidor não conhece a rota', async () => {
    vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs: [] })
    const { container, unmount } = render(<AddonShelf onPlay={vi.fn()} />)
    await waitFor(() => expect(fetchAddonCatalogs).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
    unmount()

    vi.mocked(fetchAddonCatalogs).mockRejectedValue(new Error('HTTP 404'))
    const second = render(<AddonShelf onPlay={vi.fn()} />)
    await waitFor(() => expect(fetchAddonCatalogs).toHaveBeenCalledTimes(2))
    expect(second.container).toBeEmptyDOMElement()
  })

  it('mostra as fileiras, pagina e ignora catálogo só de busca', async () => {
    ready(row, { ...row, id: 'busca', name: 'Só busca', search_only: true })
    vi.mocked(fetchAddonCatalog)
      .mockResolvedValueOnce({ ok: true, items: [item], has_more: true, next_skip: 1 })
      .mockResolvedValueOnce({ ok: true, items: [item, { ...item, id: 'sx:2', name: 'Filme Dois', poster: '' }], has_more: false })
    render(<AddonShelf onPlay={vi.fn()} />)

    expect(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()
    expect(screen.getByText('Destaques')).toBeInTheDocument()
    expect(screen.getByText('Filmes · Addon Um')).toBeInTheDocument()
    expect(screen.queryByText('Só busca')).not.toBeInTheDocument()
    expect(fetchAddonCatalog).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Mais' }))
    expect(await screen.findByRole('button', { name: 'Abrir Filme Dois' })).toBeInTheDocument()
    expect(fetchAddonCatalog).toHaveBeenLastCalledWith(row, { skip: 1 })
    expect(screen.getAllByRole('button', { name: /^Abrir / })).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'Mais' })).not.toBeInTheDocument()
  })

  it('não repete o tipo quando a fileira já tem esse nome', async () => {
    ready({ ...row, id: 'filmes', name: 'Filmes', addon_name: 'Minha lista' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [item], has_more: false })
    render(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByText('Minha lista')).toBeInTheDocument()
    expect(screen.queryByText('Filmes · Minha lista')).not.toBeInTheDocument()
  })

  it('mostra a falha de uma fileira e tenta de novo', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalog)
      .mockResolvedValueOnce({ ok: false, items: [], error: 'o addon não respondeu a tempo' })
      .mockResolvedValueOnce({ ok: true, items: [item] })
    render(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByText('o addon não respondeu a tempo')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()
  })

  it('some com a fileira vazia', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [] })
    render(<AddonShelf onPlay={vi.fn()} />)
    await waitFor(() => expect(fetchAddonCatalog).toHaveBeenCalled())
    await waitFor(() => expect(screen.queryByText('Destaques')).not.toBeInTheDocument())
  })

  it('busca nos addons e volta às fileiras ao limpar', async () => {
    ready(row)
    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows: [{ ...row, name: 'Resultados', items: [{ ...item, id: 'sx:9', name: 'Achado' }] }] })
    render(<AddonShelf onPlay={vi.fn()} />)
    const input = await screen.findByLabelText('Buscar nos addons')
    fireEvent.change(input, { target: { value: 'a' } })
    expect(searchAddons).not.toHaveBeenCalled()
    fireEvent.change(input, { target: { value: 'achado' } })
    expect(await screen.findByRole('button', { name: 'Abrir Achado' })).toBeInTheDocument()
    expect(searchAddons).toHaveBeenCalledWith('achado', expect.any(AbortSignal))

    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows: [] })
    fireEvent.change(input, { target: { value: 'nada disso' } })
    expect(await screen.findByText('Nenhum addon encontrou “nada disso”.')).toBeInTheDocument()

    vi.mocked(searchAddons).mockRejectedValue(new Error('HTTP 500'))
    fireEvent.change(input, { target: { value: 'erro aqui' } })
    expect(await screen.findByText('Nenhum addon encontrou “erro aqui”.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Limpar busca nos addons' }))
    expect(await screen.findByText('Destaques')).toBeInTheDocument()
  })

  it('abre a ficha do filme e pede as fontes do título', async () => {
    ready(row)
    vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: true, meta: { ...item, background: 'https://img.exemplo.invalid/fundo.jpg', videos: [] } })
    const onPlay = vi.fn()
    render(<AddonShelf onPlay={onPlay} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' }))

    const dialog = await screen.findByRole('dialog', { name: 'Detalhes de Filme <i>Um</i>' })
    expect(dialog).toHaveTextContent('2024 · IMDb 7.5 · Drama')
    const sources = await screen.findByTestId('addon-sources')
    expect(sources).toHaveAttribute('data-type', 'movie')
    expect(sources).toHaveAttribute('data-id', 'sx:1')
    expect(sources).toHaveAttribute('data-title', 'Filme <i>Um</i>|movie')
    fireEvent.click(screen.getByRole('button', { name: 'stub fonte' }))
    expect(onPlay).toHaveBeenCalledWith({ id: 'stub' }, undefined)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('em série, escolhe temporada e episódio antes de pedir as fontes', async () => {
    const series = { ...item, id: 'sx:9', type: 'series', name: 'Série Nove', poster: '' }
    ready({ ...row, type: 'series' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [series] })
    vi.mocked(fetchAddonMeta).mockResolvedValue({
      ok: true,
      meta: {
        ...series,
        videos: [
          { id: 'sx:9:2:1', title: '', season: 2, episode: 1, released: '', thumbnail: '' },
          { id: 'sx:9:1:2', title: 'Segundo', season: 1, episode: 2, released: '', thumbnail: '' },
          { id: 'sx:9:1:1', title: 'Piloto', season: 1, episode: 1, released: '', thumbnail: '' },
          { id: 'sx:9:0:1', title: 'Extra', season: 0, episode: 1, released: '', thumbnail: '' },
        ],
      },
    })
    render(<AddonShelf onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Série Nove' }))

    expect(await screen.findByText('Piloto')).toBeInTheDocument()
    expect(screen.queryByTestId('addon-sources')).not.toBeInTheDocument()
    expect(screen.getAllByRole('listitem').map(node => node.textContent)).toEqual(['1Piloto', '2Segundo'])
    expect(screen.getByRole('button', { name: 'Especiais' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'T2' }))
    fireEvent.click(await screen.findByText('Episódio 1'))
    const sources = await screen.findByTestId('addon-sources')
    expect(sources).toHaveAttribute('data-id', 'sx:9:2:1')
    expect(sources).toHaveAttribute('data-title', 'Série Nove · T2E1|episode')
  })

  it('canal ao vivo toca como ao vivo e lista os programas anteriores (catch-up)', async () => {
    const channel = { ...item, id: 'lista:0123456789:tv:abcdef0123456789', type: 'tv', name: 'Canal Um', poster: '' }
    ready({ ...row, type: 'tv' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [channel] })
    vi.mocked(fetchAddonMeta).mockResolvedValue({
      ok: true,
      meta: {
        ...channel,
        videos: [
          { id: `${channel.id}:cu:1800000000:60`, title: 'Jornal da Manhã', season: null, episode: null, released: '2027-01-15T08:00:00Z', thumbnail: '' },
          { id: `${channel.id}:cu:1799990000:30`, title: 'Sem hora', season: null, episode: null, released: 'nada', thumbnail: '' },
        ],
      },
    })
    render(<AddonShelf onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Canal Um' }))
    const live = await screen.findByTestId('addon-sources')
    expect(live).toHaveAttribute('data-id', channel.id)
    expect(live).toHaveAttribute('data-title', 'Canal Um|live')
    expect(await screen.findByText('Programas anteriores')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Jornal da Manhã'))
    const past = await screen.findByTestId('addon-sources')
    expect(past).toHaveAttribute('data-id', `${channel.id}:cu:1800000000:60`)
    expect(past).toHaveAttribute('data-title', 'Canal Um · Jornal da Manhã|episode')
    fireEvent.click(screen.getByText('Agora'))
    expect(await screen.findByTestId('addon-sources')).toHaveAttribute('data-id', channel.id)
  })

  it('airedAt mostra dia e hora locais e ignora data inválida', () => {
    expect(airedAt('2027-01-15T08:00:00Z')).toMatch(/\d{2}:\d{2}$/)
    expect(airedAt('nada')).toBe('')
  })

  it('avisa quando a série não tem episódios e fecha por Esc, botão e fundo', async () => {
    const series = { ...item, id: 'sx:9', type: 'series', name: 'Série Nove' }
    ready({ ...row, type: 'series' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [series, item] })
    vi.mocked(fetchAddonMeta).mockResolvedValueOnce({ ok: true, meta: { ...series, videos: [] } })
    render(<AddonShelf onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Série Nove' }))
    expect(await screen.findByText('O addon não listou episódios desta série.')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    vi.mocked(fetchAddonMeta).mockRejectedValue(new Error('HTTP 502'))
    fireEvent.click(screen.getByRole('button', { name: 'Abrir Filme <i>Um</i>' }))
    expect(await screen.findByTestId('addon-sources')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Fechar título' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Abrir Filme <i>Um</i>' }))
    await screen.findByRole('dialog')
    await act(async () => { fireEvent.mouseDown(screen.getByRole('dialog').parentElement!) })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('pede a capa http pelo proxy de imagens e a https direto', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalog).mockResolvedValue({
      ok: true,
      items: [item, { ...item, id: 'sx:2', name: 'Filme Http', poster: 'http://img.exemplo.invalid/dois.jpg' }],
      has_more: false,
    })
    const { container } = render(<AddonShelf onPlay={vi.fn()} />)
    await waitFor(() => expect(container.querySelectorAll('img').length).toBe(2))
    const sources = Array.from(container.querySelectorAll('img')).map(image => image.getAttribute('src'))
    expect(sources).toEqual([
      'https://img.exemplo.invalid/um.jpg',
      '/api/logo-proxy?url=http%3A%2F%2Fimg.exemplo.invalid%2Fdois.jpg',
    ])
  })
})
