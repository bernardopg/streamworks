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

beforeEach(() => {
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
    }))
  })

  it('troca para séries sem misturar a consulta de filmes', async () => {
    render(<CinemaPanel onPlay={vi.fn()} />)
    await screen.findByRole('button', { name: /filme teste/i })
    fireEvent.click(screen.getByRole('button', { name: /^séries$/i }))
    await waitFor(() => expect(api.fetchVodSeries).toHaveBeenCalled())
  })
})
