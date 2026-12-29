import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CinemaPanel, { withoutRepeatedTitles } from './CinemaPanel'
import * as api from '@/api/client'
import { AppContext } from '@/context/AppContext'
import { makeAppContext } from '../../test/appContext'
import { openSeries, peekSeries } from '@/lib/cinemaIntent'
import type { Channel, VodSource } from '@/types'

vi.mock('@/api/client', () => ({
  fetchTracking: () => Promise.resolve({ ok: true, services: [] }),
  fetchVodSummary: vi.fn(),
  fetchVodMovies: vi.fn(),
  fetchVodRecordings: vi.fn(),
  fetchVodSeries: vi.fn(),
  fetchVodEpisodes: vi.fn(),
  fetchVodSources: vi.fn(),
  // ADD-23: as capas dos cartões de seção vêm também da fileira do addon.
  fetchAddonCatalog: vi.fn(),
  listImage: (url: string) => url,
}))

// As fileiras de addons têm teste próprio (AddonShelf.test.tsx). O dublê só
// avisa o Cinema das fileiras e seções, como a prateleira real, e mostra a
// seção que recebeu.
const shelf = vi.hoisted(() => ({ rows: [] as unknown[], sections: [] as unknown[], mounts: 0 }))
vi.mock('./AddonShelf', async () => {
  const { useEffect } = await import('react')
  function AddonShelfStub(props: { section?: string; onCatalogs?: (rows: never[], sections: never[]) => void }) {
    useEffect(() => {
      shelf.mounts += 1
      props.onCatalogs?.(shelf.rows as never[], shelf.sections as never[])
    }, []) // eslint-disable-line react-hooks/exhaustive-deps
    return <div data-testid="addon-shelf" data-section={props.section ?? ''} />
  }
  return { default: AddonShelfStub }
})
vi.mock('./AddonSources', () => ({
  default: (props: { id: string; alt?: string[]; onPlay: (channel: unknown, variants?: unknown[]) => void; onSubtitles?: (tracks: unknown[]) => void }) => (
    <div data-testid="addon-sources" data-id={props.id} data-alt={(props.alt ?? []).join(',')}>
      <button onClick={() => props.onSubtitles?.([{ url: '/api/addons/subtitle?url=x', lang: 'por', label: 'Português' }])}>stub legendas</button>
      <button onClick={() => props.onPlay({ id: 'addon:x:tt1', title: 'Do addon' }, [{ id: 'addon:x:tt1#1' }])}>stub fonte</button>
    </div>
  ),
}))

const movie = {
  id: 'vod_1',
  title: 'Filme Teste',
  year: 2025,
  country: 'BR',
  language: 'por',
  genre: 'Drama',
  quality: 'FHD',
  logo: '',
  url: 'https://vod.example/filme.mp4',
  source: 'fixture',
  headers: { 'User-Agent': 'Cinema UA', Referer: 'https://cinema.test' },
}

const series = {
  id: 'series_1',
  title: 'Série Teste',
  country: 'BR',
  language: 'por',
  genre: 'Drama',
  quality: 'HD',
  logo: '',
  source: 'fixture',
  season_count: 1,
  episode_count: 1,
}

const episode = {
  ...movie,
  id: 'episode_1',
  title: 'Piloto',
  url: 'https://vod.example/serie/s01e01.mp4',
  season: 1,
  episode: 1,
}

const tmdbMeta = {
  tmdb_id: 10,
  imdb_id: 'tt001',
  poster_path: '/poster.jpg',
  backdrop_path: '/backdrop.jpg',
  title: 'Título Oficial',
  original_title: 'Original Title',
  year: 2025,
  overview: 'Uma sinopse.',
  genres: ['Ação', 'Drama'],
  runtime: 118,
  seasons: null,
  episodes: null,
  status: 'Released',
  network: '',
  certification: '16',
  vote: 7.4,
  vote_count: 900,
  directors: ['Diretora'],
  cast: [{ name: 'Atriz', character: 'Heroína', profile_path: '/a.jpg' }],
  imdb_rating: 7.9,
  metascore: 70,
  rt: '91%',
}

beforeEach(() => {
  vi.clearAllMocks()
  shelf.rows = []
  shelf.sections = []
  shelf.mounts = 0
  vi.mocked(api.fetchAddonCatalog).mockResolvedValue({ ok: true, items: [] })
  vi.mocked(api.fetchVodSummary).mockResolvedValue({
    ok: true,
    available: true,
    movies: 1,
    series: 1,
    recordings: 0,
    episodes: 1,
    countries: [{ value: 'BR', count: 1 }],
    genres: [{ value: 'Drama', count: 1 }],
  })
  vi.mocked(api.fetchVodMovies).mockResolvedValue({
    ok: true,
    available: true,
    total: 1,
    offset: 0,
    limit: 60,
    items: [movie],
  })
  vi.mocked(api.fetchVodRecordings).mockResolvedValue({
    ok: true,
    available: true,
    total: 0,
    offset: 0,
    limit: 60,
    items: [],
  })
  vi.mocked(api.fetchVodSeries).mockResolvedValue({
    ok: true,
    available: true,
    total: 0,
    offset: 0,
    limit: 60,
    items: [],
  })
  vi.mocked(api.fetchVodEpisodes).mockResolvedValue({
    ok: true,
    available: true,
    series,
    season: 1,
    seasons: [{ season: 1, episode_count: 1 }],
    total: 1,
    items: [episode],
  })
})

describe('CinemaPanel', () => {
  it('pede a ordem do servidor e oferece A–Z como opção', async () => {
    const page = { ok: true, available: true, total: 2, offset: 0, limit: 60 }
    const last = { ...movie, id: 'vod_z', title: 'Zebra', url: 'https://vod.example/z.mp4' }
    const first = { ...movie, id: 'vod_a', title: 'Abelha', url: 'https://vod.example/a.mp4' }
    vi.mocked(api.fetchVodMovies).mockImplementation(async opts => opts?.sort === 'title'
      ? { ...page, sort: 'title', items: [first, last] }
      : { ...page, sort: 'featured', items: [last, first] })
    render(<CinemaPanel onPlay={vi.fn()} />)
    const shown = () => screen.getAllByRole('button', { name: /^(Zebra|Abelha)$/ }).map(card => card.getAttribute('aria-label'))

    await screen.findByRole('button', { name: 'Zebra' })
    expect(shown()).toEqual(['Zebra', 'Abelha'])
    fireEvent.click(screen.getByRole('button', { name: /ordem/i }))
    fireEvent.click(screen.getByRole('button', { name: 'A–Z' }))
    await waitFor(() => expect(shown()).toEqual(['Abelha', 'Zebra']))
    fireEvent.click(screen.getByRole('button', { name: 'Limpar filtro Ordem' }))
    await waitFor(() => expect(shown()).toEqual(['Zebra', 'Abelha']))
  })

  it('não oferece a ordem quando o servidor só tem a alfabética', async () => {
    render(<CinemaPanel onPlay={vi.fn()} />)
    await screen.findByRole('button', { name: /filme teste/i })
    expect(screen.queryByRole('button', { name: /ordem/i })).not.toBeInTheDocument()
  })

  it('lista filmes do catálogo separado e envia a mídia ao player', async () => {
    const onPlay = vi.fn()
    render(<CinemaPanel onPlay={onPlay} />)

    const card = await screen.findByRole('button', { name: /filme teste/i })
    expect(screen.getByText(/streamworks cinema/i)).toBeInTheDocument()

    fireEvent.click(card)
    const dialog = await screen.findByRole('dialog', { name: /detalhes de filme teste/i })
    expect(dialog).toHaveTextContent('2025 · Drama')
    fireEvent.click(screen.getByRole('button', { name: /assistir/i }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({
      id: 'vod_1',
      title: 'Filme Teste',
      url: 'https://vod.example/filme.mp4',
      quality: 'FHD',
      headers: movie.headers,
      catalog: expect.objectContaining({ kind: 'movie' }),
    }))
  })

  it('usa capa HD do TMDB, mostra a ficha e cai para o logo se a capa falhar', async () => {
    vi.mocked(api.fetchVodMovies).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60,
      items: [{ ...movie, logo: 'https://logo.example/f.png', audio: 'legendado', meta: tmdbMeta }],
    })
    const onPlay = vi.fn()
    const { container } = render(<CinemaPanel onPlay={onPlay} />)

    const card = await screen.findByRole('button', { name: /filme teste/i })
    const poster = card.querySelector('img') as HTMLImageElement
    expect(poster.src).toBe('https://image.tmdb.org/t/p/w500/poster.jpg')
    expect(poster.getAttribute('srcset')).toContain('w780/poster.jpg 780w')
    expect(card).toHaveTextContent('7.9')
    expect(card).toHaveTextContent('LEG')
    expect(card).toHaveTextContent('Título Oficial')
    expect(container.querySelector('section img')?.getAttribute('src')).toBe('https://image.tmdb.org/t/p/w1280/backdrop.jpg')

    fireEvent.error(poster)
    expect(card.querySelector('img')?.getAttribute('src')).toBe('https://logo.example/f.png')
    fireEvent.error(card.querySelector('img') as HTMLImageElement)
    expect(card.querySelector('img')).toBeNull()

    fireEvent.click(card)
    const dialog = await screen.findByRole('dialog', { name: /detalhes de título oficial/i })
    for (const text of ['Original Title', '1h 58min', '16', 'Legendado', 'Ação', 'Rotten Tomatoes', '91%', 'Metacritic', 'Uma sinopse.', 'Diretora', 'Atriz', 'Heroína']) {
      expect(dialog).toHaveTextContent(text)
    }
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    fireEvent.click(card)
    fireEvent.click(await screen.findByRole('button', { name: /assistir/i }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ logo: 'https://image.tmdb.org/t/p/w342/poster.jpg' }))
  })

  it('consulta os addons pelo id do IMDb e leva as legendas ao player', async () => {
    vi.mocked(api.fetchVodMovies).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60,
      items: [{ ...movie, meta: tmdbMeta }],
    })
    const onPlay = vi.fn()
    render(<CinemaPanel onPlay={onPlay} />)

    fireEvent.click(await screen.findByRole('button', { name: /filme teste/i }))
    const sources = await screen.findByTestId('addon-sources')
    expect(sources).toHaveAttribute('data-id', 'tt001')
    expect(sources).toHaveAttribute('data-alt', `tmdb:${tmdbMeta.tmdb_id}`)

    // Sem legendas, o filme próprio toca como antes.
    fireEvent.click(screen.getByRole('button', { name: /^assistir/i }))
    expect(onPlay).toHaveBeenLastCalledWith(expect.not.objectContaining({ subtitles: expect.anything() }))
    expect(onPlay).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'vod_1' }))

    fireEvent.click(await screen.findByRole('button', { name: /filme teste/i }))
    fireEvent.click(await screen.findByRole('button', { name: 'stub legendas' }))
    expect(await screen.findByText('1 legenda dos seus addons no player.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /^assistir/i }))
    expect(onPlay).toHaveBeenLastCalledWith(expect.objectContaining({
      id: 'vod_1',
      subtitles: [{ url: '/api/addons/subtitle?url=x', lang: 'por', label: 'Português' }],
    }))

    // Fonte do addon escolhida na ficha fecha o drawer e vai ao player.
    fireEvent.click(await screen.findByRole('button', { name: /filme teste/i }))
    fireEvent.click(await screen.findByRole('button', { name: 'stub fonte' }))
    // As outras fontes do título seguem junto, para o player trocar entre elas.
    expect(onPlay).toHaveBeenLastCalledWith({ id: 'addon:x:tt1', title: 'Do addon' }, [{ id: 'addon:x:tt1#1' }])
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('leva todas as fontes ao player e deixa escolher por onde começar', async () => {
    const sources = [
      { id: 'vod_1', title: 'Filme Teste', url: 'https://a.example.test/1.mp4', source: 'a', quality: 'FHD', audio: 'dublado' },
      { id: 'vod_2', title: 'Filme Teste', url: 'https://b.example.test/1.mp4', source: 'b', quality: '', audio: '' },
    ] as VodSource[]
    vi.mocked(api.fetchVodMovies).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60,
      items: [{ ...movie, sources, source_count: 2, genres: ['Ficção científica'] }],
    })
    const onPlay = vi.fn()
    render(<CinemaPanel onPlay={onPlay} />)

    fireEvent.click(await screen.findByRole('button', { name: /filme teste/i }))
    fireEvent.click(await screen.findByRole('button', { name: /^assistir/i }))
    expect(onPlay.mock.lastCall?.[0]).toMatchObject({ id: 'vod_1', url: 'https://a.example.test/1.mp4' })
    expect(onPlay.mock.lastCall?.[1].map((v: Channel) => v.id)).toEqual(['vod_1', 'vod_2'])

    fireEvent.click(await screen.findByRole('button', { name: /filme teste/i }))
    fireEvent.click(await screen.findByText('Escolher a fonte (2)'))
    expect(screen.getByRole('button', { name: 'Fonte 1 · Dublado · FHD' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Fonte 2 · B' }))
    expect(onPlay.mock.lastCall?.[0]).toMatchObject({ id: 'vod_2', url: 'https://b.example.test/1.mp4', progress_key: 'vod_1' })
    expect(onPlay.mock.lastCall?.[1]).toHaveLength(2)
  })

  it('mostra ficha da série com temporadas do TMDB', async () => {
    vi.mocked(api.fetchVodSeries).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60,
      items: [{ ...series, audio: 'dual', meta: { ...tmdbMeta, title: 'Série Oficial', seasons: 4, runtime: 45, network: 'Rede', status: 'Ended', imdb_rating: null, metascore: null, rt: '', vote: 8.2, vote_count: 10, poster_path: '', cast: [{ name: 'Sem Foto', character: '', profile_path: '' }] } }],
    })
    render(<CinemaPanel onPlay={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: /^séries$/i }))
    const card = await screen.findByRole('button', { name: /série teste/i })
    expect(card).toHaveTextContent('4 temp.')
    expect(card).not.toHaveTextContent('8.2')
    fireEvent.click(card)
    const dialog = await screen.findByRole('dialog', { name: /episódios de série teste/i })
    for (const text of ['Série Oficial', '4 temporadas', '45min', 'Rede', 'Ended', 'Dual áudio', 'Criação', 'TMDB', 'Sem Foto']) {
      expect(dialog).toHaveTextContent(text)
    }
  })

  it('tira um título de continuar assistindo sem tocá-lo', async () => {
    const onPlay = vi.fn()
    const saveVodProgress = vi.fn()
    const resumed = {
      channel: { id: 'vod_9', title: 'Pela metade', url: 'u', logo: '', group: 'Cinema', source: 's', quality: 'HD' as const, tvg_id: 'vod_9', catalog: { kind: 'movie' } },
      position: 1800,
      duration: 3600,
      updatedAt: 1,
    }
    render(
      <AppContext.Provider value={makeAppContext({ continueWatching: [resumed], saveVodProgress })}>
        <CinemaPanel onPlay={onPlay} />
      </AppContext.Provider>,
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Tirar Pela metade de continuar assistindo' }))
    // Posição zero é a regra "ainda não começou", que apaga o registro.
    expect(saveVodProgress).toHaveBeenCalledWith(resumed.channel, 0, 3600)
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('abre na ficha da série escolhida na busca geral, antes ou depois de montar', async () => {
    openSeries(series)
    const { unmount } = render(<CinemaPanel onPlay={vi.fn()} />)
    expect(await screen.findByRole('dialog', { name: /episódios de série teste/i })).toBeInTheDocument()
    expect(peekSeries()).toBeNull()
    unmount()

    render(<CinemaPanel onPlay={vi.fn()} />)
    await screen.findByRole('button', { name: /filme teste/i })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    // Evento sem série guardada não muda nada.
    act(() => { window.dispatchEvent(new Event('streamworks:open-series')) })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    act(() => openSeries(series))
    expect(await screen.findByRole('dialog', { name: /episódios de série teste/i })).toBeInTheDocument()
  })

  it('troca para séries sem misturar a consulta de filmes', async () => {
    render(<CinemaPanel onPlay={vi.fn()} />)
    await screen.findByRole('button', { name: /filme teste/i })
    fireEvent.click(screen.getByRole('button', { name: /^séries$/i }))
    await waitFor(() => expect(api.fetchVodSeries).toHaveBeenCalled())
  })

  it('abre a série, lista episódios e fecha o drawer ao reproduzir', async () => {
    vi.mocked(api.fetchVodSummary).mockResolvedValue({
      ok: true, available: true, movies: 0, series: 1, recordings: 0, episodes: 1,
      countries: [], genres: [],
    })
    vi.mocked(api.fetchVodSeries).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60, items: [series],
    })
    const onPlay = vi.fn()
    render(<CinemaPanel onPlay={onPlay} />)

    fireEvent.click(screen.getByRole('button', { name: /^séries$/i }))
    fireEvent.click(await screen.findByRole('button', { name: /série teste/i }))
    expect(await screen.findByRole('dialog', { name: /episódios de série teste/i })).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: /piloto/i }))

    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({
      id: 'episode_1',
      catalog: expect.objectContaining({ kind: 'episode' }),
    }))
    expect(screen.queryByRole('dialog', { name: /episódios de série teste/i })).not.toBeInTheDocument()
  })

  it('classifica gravações corretamente ao enviar para o player', async () => {
    vi.mocked(api.fetchVodSummary).mockResolvedValue({
      ok: true, available: true, movies: 0, series: 0, recordings: 1, episodes: 0,
      countries: [], genres: [],
    })
    vi.mocked(api.fetchVodRecordings).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60,
      items: [{ ...movie, id: 'recording_1', title: 'Gravação Teste' }],
    })
    const onPlay = vi.fn()
    render(<CinemaPanel onPlay={onPlay} />)

    fireEvent.click(screen.getByRole('button', { name: /^programas$/i }))
    fireEvent.click(await screen.findByRole('button', { name: /gravação teste/i }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({
      catalog: expect.objectContaining({ kind: 'recording' }),
    }))
  })

  it('diferencia falha de API de catálogo ainda não publicado e permite tentar novamente', async () => {
    vi.mocked(api.fetchVodSummary)
      .mockRejectedValueOnce(new Error('backend offline'))
      .mockResolvedValueOnce({
        ok: true, available: true, movies: 1, series: 0, recordings: 0, episodes: 0,
        countries: [], genres: [],
      })
    render(<CinemaPanel onPlay={vi.fn()} />)

    expect(await screen.findByText(/cinema indisponível/i)).toBeInTheDocument()
    expect(screen.getByText(/backend offline/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /tentar novamente/i }))
    expect(await screen.findByRole('button', { name: /filme teste/i })).toBeInTheDocument()
  })

  it('sem catálogo próprio, ainda mostra continuar assistindo dos títulos de addon', async () => {
    vi.mocked(api.fetchVodSummary).mockResolvedValue({
      ok: true, available: false, movies: 0, series: 0, recordings: 0, episodes: 0,
      countries: [], genres: [],
    })
    const onPlay = vi.fn()
    const addonTitle = {
      channel: { id: 'addon:movie:tt9', title: 'Filme do addon', url: 'u', logo: '', group: 'Addons', source: 'Addon', quality: 'HD' as const, tvg_id: 'tt9', catalog: { kind: 'movie' } },
      position: 600,
      duration: 3600,
      updatedAt: 1,
    }
    render(
      <AppContext.Provider value={makeAppContext({ continueWatching: [addonTitle] })}>
        <CinemaPanel onPlay={onPlay} />
      </AppContext.Provider>,
    )
    expect(await screen.findByText('Cinema ainda vazio')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Abrir o Pipeline' })).toHaveAttribute('href', '#/operations/pipeline')
    fireEvent.click(screen.getByRole('button', { name: 'Continuar Filme do addon' }))
    await waitFor(() => expect(onPlay).toHaveBeenCalledWith(addonTitle.channel))
  })

  it('esconde abas vazias, filtra por país e gênero e mostra continuar assistindo', async () => {
    const onPlay = vi.fn()
    const resumed = {
      channel: { id: 'vod_9', title: 'Pela metade', url: 'u', logo: '', group: 'Cinema', source: 's', quality: 'HD' as const, tvg_id: 'vod_9', catalog: { kind: 'movie' } },
      position: 1800,
      duration: 3600,
      updatedAt: 1,
    }
    const live = { ...resumed, channel: { ...resumed.channel, id: 'live', catalog: { kind: 'linear' } } }
    render(
      <AppContext.Provider value={makeAppContext({ continueWatching: [resumed, live] })}>
        <CinemaPanel onPlay={onPlay} />
      </AppContext.Provider>,
    )
    await screen.findByRole('button', { name: /filme teste/i })
    expect(screen.queryByRole('button', { name: /^programas$/i })).not.toBeInTheDocument()
    expect(screen.queryByText('programas')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Continuar Pela metade' }))
    await waitFor(() => expect(onPlay).toHaveBeenCalledWith(resumed.channel))
    expect(screen.getByText('Parou em 30:00')).toBeInTheDocument()
    expect(screen.getByText('Faltam 30min')).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: '50% assistido' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /^país/i }))
    fireEvent.click(screen.getByRole('option', { name: /brasil/i }).querySelector('button')!)
    await waitFor(() => expect(api.fetchVodMovies).toHaveBeenLastCalledWith(expect.objectContaining({ country: 'BR' })))
    fireEvent.click(screen.getByRole('button', { name: /^gênero/i }))
    fireEvent.click(screen.getByRole('option', { name: /drama/i }).querySelector('button')!)
    await waitFor(() => expect(api.fetchVodMovies).toHaveBeenLastCalledWith(expect.objectContaining({ genre: 'Drama' })))
  })

  it('abre na primeira aba com títulos quando não há filmes', async () => {
    vi.mocked(api.fetchVodSummary).mockResolvedValue({
      ok: true, available: true, movies: 0, series: 1, recordings: 0, episodes: 1,
      countries: [], genres: [],
    })
    vi.mocked(api.fetchVodSeries).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60, items: [series],
    })
    render(<CinemaPanel onPlay={vi.fn()} />)
    expect(await screen.findByRole('button', { name: /série teste/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^filmes$/i })).not.toBeInTheDocument()
  })

  it('recolhe títulos repetidos sem perder a paginação e ignora logo em http puro', () => {
    const item = (id: string, title: string, year: number | null, extra: Record<string, unknown> = {}) => ({ id, title, year, ...extra })
    const first = withoutRepeatedTitles([], [
      item('1', '#Comvocê: Volume 2', 2021),
      item('2', '#ComVocê: Volume 2', 2021),
      item('3', '#Comvocê: Volume 2', 2019),
      item('4', 'Outro nome', 2021, { meta: { title: '#Comvocê: Volume 2' } }),
    ])
    expect(first.map(entry => entry.id)).toEqual(['1', '3'])
    // A página seguinte não repete o que já está na grade.
    const second = withoutRepeatedTitles(first, [item('5', '#comvoce: volume 2', 2021), item('6', 'Natal', null)])
    expect(second.map(entry => entry.id)).toEqual(['1', '3', '5', '6'])
  })
})

describe('CinemaPanel - ADD-23: seções do Cinema', () => {
  const animeRow = { addon: 'org.exemplo', addon_name: 'Addon', type: 'anime', id: 'em-alta', name: 'Em alta', search: false, search_only: false, genres: [], paged: false, section: 'anime' }
  const text = { description: 'Descrição da seção.' }

  function withSections() {
    shelf.rows = [{ ...animeRow, id: 'busca', search_only: true }, animeRow]
    shelf.sections = [
      { id: 'anime', label: 'Animes', ...text, rows: 1 },
      { id: 'dorama', label: 'Doramas', ...text, rows: 2 },
    ]
    vi.mocked(api.fetchVodSummary).mockResolvedValue({
      ok: true, available: true, movies: 9, series: 5, recordings: 1, episodes: 40,
      countries: [{ value: 'BR', count: 1 }], genres: [{ value: 'Drama', count: 1 }],
      sections: [
        { id: 'anime', label: 'Animes', ...text, movies: 0, series: 2 },
        { id: 'novelinha', label: 'Novelinhas', ...text, movies: 3, series: 0 },
      ],
    })
    vi.mocked(api.fetchVodSeries).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60, items: [{ ...series, meta: tmdbMeta }],
    })
  }

  it('mostra as seções dos addons e do catálogo próprio, com capas', async () => {
    withSections()
    vi.mocked(api.fetchAddonCatalog).mockResolvedValue({ ok: true, items: [{ poster: 'https://img.exemplo.invalid/anime.jpg' }] } as never)
    const { container } = render(<CinemaPanel onPlay={vi.fn()} />)

    const nav = await screen.findByRole('navigation', { name: 'Seções do Cinema' })
    await waitFor(() => expect([...nav.querySelectorAll('button')].map(button => button.textContent)).toEqual([
      'TudoFilmes, séries e addons',
      'Animes2 títulos · 1 fileira',
      'Doramas2 fileiras',
      'Novelinhas3 títulos',
    ]))
    // Capas: as do catálogo próprio primeiro, completadas pela primeira
    // fileira da seção que aparece no Cinema (a só de busca não serve).
    await waitFor(() => expect(nav.querySelectorAll('img')).toHaveLength(2))
    expect(api.fetchVodSeries).toHaveBeenCalledWith({ section: 'anime', limit: 12 })
    expect(api.fetchVodMovies).toHaveBeenCalledWith({ section: 'novelinha', limit: 12 })
    expect(api.fetchAddonCatalog).toHaveBeenCalledWith(animeRow)
    expect(container.querySelector('nav img')).toHaveAttribute('src', 'https://image.tmdb.org/t/p/w342/poster.jpg')
  })

  it('a seção escolhida filtra as fileiras e o catálogo próprio', async () => {
    withSections()
    render(<CinemaPanel onPlay={vi.fn()} />)
    await screen.findByRole('button', { name: /filme teste/i })
    // Um gênero escolhido antes não vai junto: a seção já é um conjunto deles.
    fireEvent.click(screen.getByRole('button', { name: /^gênero/i }))
    fireEvent.click(screen.getByRole('option', { name: /drama/i }).querySelector('button')!)
    await waitFor(() => expect(api.fetchVodMovies).toHaveBeenLastCalledWith(expect.objectContaining({ genre: 'Drama', section: '' })))

    fireEvent.click(screen.getByRole('button', { name: /^animes/i }))
    expect(screen.getByRole('heading', { level: 1, name: 'Animes' })).toBeInTheDocument()
    expect(screen.getByText('Descrição da seção.')).toBeInTheDocument()
    expect(screen.getByTestId('addon-shelf')).toHaveAttribute('data-section', 'anime')
    // Anime só tem séries aqui: a aba Filmes some e a lista é a de séries.
    await waitFor(() => expect(api.fetchVodSeries).toHaveBeenLastCalledWith(expect.objectContaining({ section: 'anime', genre: '', limit: 60 })))
    expect(await screen.findByRole('button', { name: /série teste/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^filmes$/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^programas$/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^gênero/i })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^país/i })).toBeInTheDocument()
    // Os números do topo são os da seção.
    expect(screen.getByText('séries').previousSibling).toHaveTextContent('2')
    expect(screen.queryByText('episódios')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /^novelinhas/i }))
    await waitFor(() => expect(api.fetchVodMovies).toHaveBeenLastCalledWith(expect.objectContaining({ section: 'novelinha', limit: 60 })))
    expect(screen.getByRole('heading', { level: 1, name: 'Novelinhas' })).toBeInTheDocument()

    // "Tudo" desfaz: volta o catálogo inteiro, com o gênero de antes.
    fireEvent.click(screen.getByRole('button', { name: /^tudo/i }))
    expect(screen.getByRole('heading', { level: 1, name: 'Filmes, séries e programas' })).toBeInTheDocument()
    expect(screen.getByTestId('addon-shelf')).toHaveAttribute('data-section', '')
    await waitFor(() => expect(api.fetchVodMovies).toHaveBeenLastCalledWith(expect.objectContaining({ section: '', genre: 'Drama' })))
    expect(screen.getByText('episódios')).toBeInTheDocument()
  })

  it('seção que só existe nos addons esconde o catálogo próprio e não o consulta', async () => {
    withSections()
    render(<CinemaPanel onPlay={vi.fn()} />)
    await screen.findByRole('button', { name: /filme teste/i })
    // Aguarde também a prévia da última fileira antes de isolar o clique.
    await waitFor(() => expect(api.fetchVodMovies).toHaveBeenCalledWith({ section: 'novelinha', limit: 12 }))
    vi.mocked(api.fetchVodMovies).mockClear()
    vi.mocked(api.fetchVodSeries).mockClear()

    fireEvent.click(screen.getByRole('button', { name: /^doramas/i }))
    expect(screen.getByRole('heading', { level: 1, name: 'Doramas' })).toBeInTheDocument()
    expect(screen.getByTestId('addon-shelf')).toHaveAttribute('data-section', 'dorama')
    expect(screen.queryByPlaceholderText(/buscar em/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /filme teste/i })).not.toBeInTheDocument()
    await act(async () => { await Promise.resolve() })
    expect(api.fetchVodMovies).not.toHaveBeenCalled()
    expect(api.fetchVodSeries).not.toHaveBeenCalled()
  })

  it('sem catálogo próprio, as seções dos addons continuam valendo', async () => {
    withSections()
    vi.mocked(api.fetchVodSummary).mockResolvedValue({
      ok: true, available: false, movies: 0, series: 0, recordings: 0, episodes: 0, countries: [], genres: [],
    })
    render(<CinemaPanel onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: /^animes/i }))
    expect(screen.getByTestId('addon-shelf')).toHaveAttribute('data-section', 'anime')
    expect(screen.getByRole('button', { name: /^animes/i })).toHaveAttribute('aria-pressed', 'true')
    // O resumo chegar ("sem catálogo") troca a forma da tela, mas a prateleira
    // segue montada: remontar pedia as fileiras dos addons outra vez.
    expect(await screen.findByText('Cinema ainda vazio')).toBeInTheDocument()
    expect(shelf.mounts).toBe(1)
    expect(screen.getByTestId('addon-shelf')).toHaveAttribute('data-section', 'anime')
  })

  it('com a API do catálogo fora do ar, as seções dos addons aparecem junto do erro', async () => {
    withSections()
    vi.mocked(api.fetchVodSummary).mockRejectedValue(new Error('HTTP 500'))
    render(<CinemaPanel onPlay={vi.fn()} />)
    expect(await screen.findByRole('button', { name: /^doramas/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^novelinhas/i })).not.toBeInTheDocument()
  })
})

describe('CinemaPanel - COV-07: bordas', () => {
  it('lista indisponível mostra o erro e tenta de novo; rejeição crua também aparece', async () => {
    vi.mocked(api.fetchVodMovies)
      .mockResolvedValueOnce({ ok: true, available: false, total: 0, offset: 0, limit: 60, items: [] })
      .mockRejectedValueOnce('tempo esgotado')
    render(<CinemaPanel onPlay={vi.fn()} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('O catálogo VOD ainda não está disponível.')
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('tempo esgotado')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByRole('button', { name: /filme teste/i })).toBeInTheDocument()
  })

  it('carregar mais pede a partir do que o servidor já entregou', async () => {
    vi.mocked(api.fetchVodMovies)
      .mockResolvedValueOnce({ ok: true, available: true, total: 2, offset: 0, limit: 60, items: [movie] })
      .mockResolvedValueOnce({ ok: true, available: true, total: 2, offset: 1, limit: 60, items: [{ ...movie, id: 'vod_2', title: 'Outro Filme', url: 'https://vod.example/2.mp4' }] })
    render(<CinemaPanel onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Carregar mais' }))
    expect(await screen.findByRole('button', { name: /outro filme/i })).toBeInTheDocument()
    expect(vi.mocked(api.fetchVodMovies)).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 1 }))
    expect(screen.queryByRole('button', { name: 'Carregar mais' })).not.toBeInTheDocument()
  })

  it('busca sem resultado avisa e o X limpa a busca', async () => {
    render(<CinemaPanel onPlay={vi.fn()} />)
    await screen.findByRole('button', { name: /filme teste/i })
    vi.mocked(api.fetchVodMovies).mockResolvedValue({ ok: true, available: true, total: 0, offset: 0, limit: 60, items: [] })
    fireEvent.change(screen.getByPlaceholderText('Buscar em filmes'), { target: { value: 'zzz' } })
    expect(await screen.findByText('Nenhum título encontrado com estes filtros.')).toBeInTheDocument()
    expect(vi.mocked(api.fetchVodMovies)).toHaveBeenLastCalledWith(expect.objectContaining({ q: 'zzz' }))
    fireEvent.click(screen.getByRole('button', { name: 'Limpar busca' }))
    expect(screen.getByPlaceholderText('Buscar em filmes')).toHaveValue('')
  })

  it('filme sem ficha nem ano: texto de reserva, qualidade desconhecida vira HD e o fundo fecha', async () => {
    vi.mocked(api.fetchVodMovies).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60,
      items: [{ ...movie, year: undefined, genre: '', quality: 'UHD' }],
    })
    const onPlay = vi.fn()
    render(<CinemaPanel onPlay={onPlay} />)
    fireEvent.click(await screen.findByRole('button', { name: /filme teste/i }))
    const dialog = await screen.findByRole('dialog', { name: /detalhes de filme teste/i })
    expect(dialog).toHaveTextContent('Sem ficha técnica para este título.')
    fireEvent.mouseDown(dialog)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.mouseDown(dialog.parentElement as HTMLElement)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /filme teste/i }))
    fireEvent.click(await screen.findByRole('button', { name: /assistir/i }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ quality: 'HD', group: 'Cinema' }))
  })

  it('ficha de série: criação, elenco sem foto, duração curta e nota TMDB com poucos votos', async () => {
    const meta = {
      ...tmdbMeta,
      seasons: 3,
      runtime: 45,
      certification: 'XX',
      imdb_rating: null,
      metascore: null,
      rt: '',
      vote: 6.1,
      vote_count: 5,
      status: 'Encerrada',
      cast: [{ name: 'Zé Ninguém', character: '', profile_path: '' }],
    }
    vi.mocked(api.fetchVodSummary).mockResolvedValue({
      ok: true, available: true, movies: 0, series: 1, recordings: 0, episodes: 1, countries: [], genres: [],
    })
    vi.mocked(api.fetchVodSeries).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60, items: [{ ...series, meta, audio: 'dublado' }],
    })
    render(<CinemaPanel onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: /série teste|título oficial/i }))
    const dialog = await screen.findByRole('dialog', { name: /episódios de série teste/i })
    expect(dialog).toHaveTextContent('1 temporadas · 1 episódios · Encerrada')
    expect(dialog).toHaveTextContent('45min')
    expect(dialog).toHaveTextContent('3 temporadas')
    expect(dialog).toHaveTextContent('Dublado')
    expect(dialog).toHaveTextContent('Criação')
    expect(dialog).toHaveTextContent('TMDB6.1')
    expect(dialog).not.toHaveTextContent('IMDb')
    expect(screen.getByText('Z')).toBeInTheDocument()
    expect(screen.getByText('XX')).toHaveClass('border-white/20')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('episódios: erro com nova tentativa, temporada vazia e troca de temporada', async () => {
    vi.mocked(api.fetchVodSummary).mockResolvedValue({
      ok: true, available: true, movies: 0, series: 1, recordings: 0, episodes: 2, countries: [], genres: [],
    })
    vi.mocked(api.fetchVodSeries).mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 60, items: [series],
    })
    const seasons = [{ season: 1, episode_count: 1 }, { season: 2, episode_count: 0 }]
    vi.mocked(api.fetchVodEpisodes)
      .mockResolvedValueOnce({ ok: true, available: false, series, season: 1, seasons: [], total: 0, items: [] })
      .mockResolvedValueOnce({ ok: true, available: true, series, season: 1, seasons, total: 1, items: [{ ...episode, episode: null, quality: '' }] })
      .mockResolvedValueOnce({ ok: true, available: true, series, season: 2, seasons, total: 0, items: [] })
      .mockRejectedValueOnce('sem rede')
    render(<CinemaPanel onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: /série teste/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Os episódios desta série ainda não estão disponíveis.')
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('Episódio —')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /temporada 2/i }))
    expect(await screen.findByText('Nenhum episódio encontrado nesta temporada.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /temporada 2/i })).toHaveAttribute('aria-pressed', 'true')
    expect(vi.mocked(api.fetchVodEpisodes)).toHaveBeenLastCalledWith('series_1', 2)
    fireEvent.click(screen.getByRole('button', { name: /temporada 1/i }))
    expect(await screen.findByText('sem rede')).toBeInTheDocument()
    const dialog = screen.getByRole('dialog')
    fireEvent.mouseDown(dialog.parentElement as HTMLElement)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('série salva sem capa ganha a da resposta, e o episódio mostra nome ou número', async () => {
    vi.mocked(api.fetchVodEpisodes).mockResolvedValue({
      ok: true, available: true, season: 1, seasons: [{ season: 1, episode_count: 2 }],
      series: { ...series, meta: { ...tmdbMeta, title: 'Série Teste', poster_path: '/capa.jpg' } },
      items: [
        { ...episode, title: 'Série Teste S01E01', episode_title: 'A Chegada', quality: 'HD' },
        { ...episode, id: 'episode_2', title: 'Série Teste S01E02', episode: 2, episode_title: null, quality: 'HD' },
      ],
    })
    render(<CinemaPanel onPlay={vi.fn()} />)
    act(() => openSeries(series))
    const dialog = await screen.findByRole('dialog', { name: /episódios de série teste/i })
    expect(await within(dialog).findByText('A Chegada')).toBeInTheDocument()
    expect(within(dialog).getByText('Episódio 1 · HD')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: /^Episódio 2\s*HD$/ })).toBeInTheDocument()
    expect(dialog).not.toHaveTextContent('S01E0')
    expect(dialog.querySelector('header img')).toHaveAttribute('src', expect.stringContaining('/capa.jpg'))
  })

  it('falha do resumo com valor cru também vira mensagem', async () => {
    vi.mocked(api.fetchVodSummary).mockRejectedValueOnce('502')
    render(<CinemaPanel onPlay={vi.fn()} />)
    expect(await screen.findByText(/cinema indisponível/i)).toBeInTheDocument()
    expect(screen.getByText(/502/)).toBeInTheDocument()
  })
})

it('usa identidade externa para unir traduções e separar homônimos', () => {
  const original = { title: 'Nome', meta: { ...tmdbMeta, imdb_id: 'tt123' } }
  const other = { title: 'Nome', meta: { ...tmdbMeta, imdb_id: 'tt456' } }
  expect(withoutRepeatedTitles([original], [{...original, title:'Title'},other])).toEqual([original,other])
})
