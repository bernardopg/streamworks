import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CinemaPanel from './CinemaPanel'
import * as api from '@/api/client'

vi.mock('@/api/client', () => ({
  fetchVodSummary: vi.fn(),
  fetchVodMovies: vi.fn(),
  fetchVodRecordings: vi.fn(),
  fetchVodSeries: vi.fn(),
  fetchVodEpisodes: vi.fn(),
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

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.fetchVodSummary).mockResolvedValue({
    ok: true,
    available: true,
    movies: 1,
    series: 0,
    recordings: 0,
    episodes: 0,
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
  it('lista filmes do catálogo separado e envia a mídia ao player', async () => {
    const onPlay = vi.fn()
    render(<CinemaPanel onPlay={onPlay} />)

    const card = await screen.findByRole('button', { name: /filme teste/i })
    expect(screen.getByText(/streamworks cinema/i)).toBeInTheDocument()

    fireEvent.click(card)
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({
      id: 'vod_1',
      title: 'Filme Teste',
      url: 'https://vod.example/filme.mp4',
      quality: 'FHD',
      catalog: expect.objectContaining({ kind: 'movie' }),
    }))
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
})
