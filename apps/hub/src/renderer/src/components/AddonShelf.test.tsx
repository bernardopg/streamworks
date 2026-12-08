import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddonCatalog, fetchAddonCatalogs, fetchAddonMeta, fetchAddonStreams, searchAddons } from '@/api/client'
import type { AddonCatalogRow, AddonItem, AddonStream } from '@/api/client'
import AddonShelf, { formatSize, streamChannel, streamQuality } from './AddonShelf'

vi.mock('@/api/client', () => ({
  fetchAddonCatalogs: vi.fn(),
  fetchAddonCatalog: vi.fn(),
  fetchAddonMeta: vi.fn(),
  fetchAddonStreams: vi.fn(),
  searchAddons: vi.fn(),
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

const stream: AddonStream = {
  kind: 'url',
  name: 'Sintético 1080p',
  title: '<script>alert(1)</script>',
  headers: { Referer: 'https://cdn.exemplo.invalid/' },
  not_web_ready: true,
  filename: '',
  size: 3 * 1024 ** 3,
  url: 'https://cdn.exemplo.invalid/um.m3u8',
  addon: 'org.exemplo.um',
  addon_name: 'Addon Um',
  playable: true,
  reason: '',
}

function ready(...catalogs: AddonCatalogRow[]) {
  vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs })
  vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [item], has_more: false })
  vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: false, meta: null })
  vi.mocked(fetchAddonStreams).mockResolvedValue({ ok: true, streams: [], addons: [] })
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
    expect(screen.queryByText('Só busca')).not.toBeInTheDocument()
    expect(fetchAddonCatalog).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Mais' }))
    expect(await screen.findByRole('button', { name: 'Abrir Filme Dois' })).toBeInTheDocument()
    expect(fetchAddonCatalog).toHaveBeenLastCalledWith(row, { skip: 1 })
    expect(screen.getAllByRole('button', { name: /^Abrir / })).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'Mais' })).not.toBeInTheDocument()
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

  it('abre a ficha, lista streams por addon e toca só o que é url', async () => {
    ready(row)
    vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: true, meta: { ...item, background: 'https://img.exemplo.invalid/fundo.jpg', videos: [] } })
    vi.mocked(fetchAddonStreams).mockResolvedValue({
      ok: true,
      streams: [
        stream,
        { ...stream, kind: 'infoHash', name: '', title: '', url: undefined, playable: false, reason: 'torrent precisa de um resolvedor', size: null, not_web_ready: false },
        { ...stream, kind: 'externalUrl', name: 'Loja', title: '', url: undefined, external_url: 'https://loja.exemplo.invalid/t', playable: false, size: 5 * 1024 ** 2, not_web_ready: false, addon: 'org.exemplo.dois', addon_name: 'Addon Dois' },
        { ...stream, kind: 'ytId', name: 'Trailer', title: '', url: undefined, yt_id: 'abcDEF123_-', playable: false, size: null, not_web_ready: false, addon: 'org.exemplo.dois', addon_name: 'Addon Dois' },
      ],
      addons: [
        { id: 'org.exemplo.um', name: 'Addon Um', status: 'ok', message: '', count: 2 },
        { id: 'org.exemplo.lento', name: 'Lento', status: 'timeout', message: 'o addon não respondeu a tempo', count: 0 },
      ],
    })
    const onPlay = vi.fn()
    render(<AddonShelf onPlay={onPlay} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' }))

    const dialog = await screen.findByRole('dialog', { name: 'Detalhes de Filme <i>Um</i>' })
    expect(dialog).toHaveTextContent('2024 · IMDb 7.5 · Drama')
    expect(await screen.findByText('<script>alert(1)</script>')).toBeInTheDocument()
    expect(dialog.querySelector('script')).toBeNull()
    expect(screen.getByText('3.0 GB · pode não tocar no navegador')).toBeInTheDocument()
    expect(screen.getByText('torrent precisa de um resolvedor')).toBeInTheDocument()
    expect(screen.getByText('Indisponível')).toBeInTheDocument()
    expect(screen.getByText('5 MB')).toBeInTheDocument()
    const links = screen.getAllByRole('link', { name: 'Abrir fora' })
    expect(links.map(link => link.getAttribute('href'))).toEqual([
      'https://loja.exemplo.invalid/t',
      'https://www.youtube.com/watch?v=abcDEF123_-',
    ])
    expect(links[0]).toHaveAttribute('rel', 'noreferrer noopener')
    expect(screen.getByText('Sem resposta: Lento (o addon não respondeu a tempo).')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Assistir Sintético 1080p' }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({
      id: 'addon:org.exemplo.um:sx:1',
      url: 'https://cdn.exemplo.invalid/um.m3u8',
      headers: { Referer: 'https://cdn.exemplo.invalid/' },
      quality: 'FHD',
      source: 'Addon Um',
    }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('em série, escolhe temporada e episódio antes de pedir streams', async () => {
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
    vi.mocked(fetchAddonStreams).mockResolvedValue({ ok: true, streams: [{ ...stream, headers: {} }], addons: [] })
    const onPlay = vi.fn()
    render(<AddonShelf onPlay={onPlay} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Série Nove' }))

    expect(await screen.findByText('Piloto')).toBeInTheDocument()
    expect(fetchAddonStreams).not.toHaveBeenCalled()
    expect(screen.getAllByRole('listitem').map(node => node.textContent)).toEqual(['1Piloto', '2Segundo'])
    expect(screen.getByRole('button', { name: 'Especiais' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'T2' }))
    fireEvent.click(await screen.findByText('Episódio 1'))
    await waitFor(() => expect(fetchAddonStreams).toHaveBeenCalledWith('series', 'sx:9:2:1', expect.any(AbortSignal)))
    fireEvent.click(await screen.findByRole('button', { name: 'Assistir Sintético 1080p' }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({
      id: 'addon:org.exemplo.um:sx:9:2:1',
      title: 'Série Nove · T2E1',
      headers: undefined,
      catalog: expect.objectContaining({ kind: 'episode' }),
    }))
  })

  it('avisa quando a série não tem episódios e quando os streams falham', async () => {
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
    vi.mocked(fetchAddonStreams).mockRejectedValue(new Error('HTTP 502'))
    fireEvent.click(screen.getByRole('button', { name: 'Abrir Filme <i>Um</i>' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 502')
    fireEvent.click(screen.getByRole('button', { name: 'Fechar título' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    vi.mocked(fetchAddonStreams).mockResolvedValue({ ok: true, streams: [], addons: [] })
    fireEvent.click(screen.getByRole('button', { name: 'Abrir Filme <i>Um</i>' }))
    expect(await screen.findByText('Nenhum addon habilitado tem stream para este título.')).toBeInTheDocument()
    await act(async () => { fireEvent.mouseDown(screen.getByRole('dialog').parentElement!) })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('helpers de stream', () => {
  it('deduz a qualidade pelo texto do addon', () => {
    expect(streamQuality('Fonte 2160p HDR')).toBe('4K')
    expect(streamQuality('4K DV')).toBe('4K')
    expect(streamQuality('WEB 1080p')).toBe('FHD')
    expect(streamQuality('DVD 480p')).toBe('SD')
    expect(streamQuality('720p')).toBe('HD')
    expect(streamQuality('')).toBe('HD')
  })

  it('formata tamanhos', () => {
    expect(formatSize(null)).toBe('')
    expect(formatSize(1024)).toBe('1 MB')
    expect(formatSize(700 * 1024 ** 2)).toBe('700 MB')
    expect(formatSize(2.5 * 1024 ** 3)).toBe('2.5 GB')
  })

  it('monta o canal do player sem cabeçalhos vazios', () => {
    const channel = streamChannel({ ...stream, headers: {}, url: undefined }, { ...item, genres: [] })
    expect(channel.url).toBe('')
    expect(channel.headers).toBeUndefined()
    expect(channel.catalog).toEqual(expect.objectContaining({ kind: 'movie', genre: '' }))
  })
})
