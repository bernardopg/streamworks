import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddonCatalog, fetchVodMovies, fetchVodSeries } from '@/api/client'
import { loadSectionCovers, mergeSections, sectionSummary } from './cinemaSections'
import type { CinemaSection } from './cinemaSections'

vi.mock('@/api/client', () => ({
  fetchAddonCatalog: vi.fn(),
  fetchVodMovies: vi.fn(),
  fetchVodSeries: vi.fn(),
  listImage: (url: string) => (url.startsWith('http://') ? `/api/logo-proxy?url=${encodeURIComponent(url)}` : url),
}))

const text = { label: 'Rótulo', description: 'Descrição' }

function section(changes: Partial<CinemaSection>): CinemaSection {
  return { id: 'anime', ...text, rows: 0, movies: 0, series: 0, ...changes }
}

function vodPage(items: { poster?: string; logo?: string }[]) {
  return {
    ok: true,
    available: true,
    total: items.length,
    offset: 0,
    limit: 12,
    items: items.map((entry, index) => ({
      id: `v${index}`,
      title: `Título ${index}`,
      logo: entry.logo ?? '',
      meta: entry.poster ? { poster_path: entry.poster } : null,
    })),
  } as never
}

function addonPage(posters: string[]) {
  return { ok: true, items: posters.map((poster, index) => ({ id: `a${index}`, poster })) } as never
}

describe('mergeSections', () => {
  it('junta addons e catálogo próprio na ordem fixa das seções', () => {
    const merged = mergeSections(
      [
        { id: 'desenho', ...text, rows: 2 },
        { id: 'anime', ...text, rows: 5 },
      ],
      [
        { id: 'novela', ...text, movies: 0, series: 45 },
        { id: 'anime', label: 'Animes', description: 'Do catálogo', movies: 1, series: 69 },
      ],
    )
    expect(merged.map(item => item.id)).toEqual(['anime', 'novela', 'desenho'])
    // A seção que vem dos dois lados soma as fileiras aos títulos.
    expect(merged[0]).toEqual({ id: 'anime', label: 'Animes', description: 'Do catálogo', rows: 5, movies: 1, series: 69 })
    expect(merged[1]).toMatchObject({ rows: 0, series: 45 })
    expect(merged[2]).toMatchObject({ rows: 2, movies: 0, series: 0 })
  })

  it('tira a seção vazia e põe no fim a que este Hub não conhece', () => {
    const merged = mergeSections(
      [
        { id: 'documentario', ...text, rows: 1 },
        { id: 'dorama', ...text, rows: 0 },
        { id: 'novelinha', ...text, rows: 3 },
      ],
      [{ id: 'dorama', ...text, movies: 0, series: 0 }],
    )
    expect(merged.map(item => item.id)).toEqual(['novelinha', 'documentario'])
  })

  it('sem resposta de nenhum dos dois, não há seções', () => {
    expect(mergeSections()).toEqual([])
    expect(mergeSections(undefined, undefined)).toEqual([])
  })
})

describe('sectionSummary', () => {
  it('conta títulos e fileiras, no singular e no plural, sem a parte vazia', () => {
    expect(sectionSummary(section({ series: 69, rows: 5 }))).toBe('69 títulos · 5 fileiras')
    expect(sectionSummary(section({ movies: 1 }))).toBe('1 título')
    expect(sectionSummary(section({ rows: 1 }))).toBe('1 fileira')
    // O número compacto do pt-BR liga "2,5" a "mil" com espaço que não quebra.
    expect(sectionSummary(section({ movies: 2100, series: 400 }))).toBe('2,5\u00a0mil títulos')
    expect(sectionSummary(section({}))).toBe('')
  })
})

describe('loadSectionCovers', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('usa as capas das séries do catálogo próprio, sem repetir e sem logo em http', async () => {
    vi.mocked(fetchVodSeries).mockResolvedValue(vodPage([
      { poster: '/a.jpg' },
      { poster: '/a.jpg' },
      { logo: 'http://img.exemplo.invalid/sem-https.png' },
      { logo: 'https://img.exemplo.invalid/logo.png' },
      { poster: '/b.jpg' },
      { poster: '/c.jpg' },
      { poster: '/d.jpg' },
    ]))
    const covers = await loadSectionCovers(section({ id: 'dorama', series: 53, movies: 9 }), { addon: 'x', type: 'series', id: 'top' })
    expect(fetchVodSeries).toHaveBeenCalledWith({ section: 'dorama', limit: 12 })
    expect(fetchVodMovies).not.toHaveBeenCalled()
    expect(covers).toEqual([
      'https://image.tmdb.org/t/p/w342/a.jpg',
      'https://img.exemplo.invalid/logo.png',
      'https://image.tmdb.org/t/p/w342/b.jpg',
      'https://image.tmdb.org/t/p/w342/c.jpg',
    ])
    // Já tem as quatro: a fileira do addon nem é pedida.
    expect(fetchAddonCatalog).not.toHaveBeenCalled()
  })

  it('seção só de filmes pede filmes e completa com a fileira do addon', async () => {
    vi.mocked(fetchVodMovies).mockResolvedValue(vodPage([{ poster: '/f.jpg' }]))
    vi.mocked(fetchAddonCatalog).mockResolvedValue(addonPage(['http://painel.exemplo.invalid/p.jpg', '', 'https://img.exemplo.invalid/q.jpg']))
    const row = { addon: 'org.exemplo', type: 'desenho', id: 'desenho' }
    const covers = await loadSectionCovers(section({ id: 'desenho', movies: 3 }), row)
    expect(fetchVodMovies).toHaveBeenCalledWith({ section: 'desenho', limit: 12 })
    expect(fetchAddonCatalog).toHaveBeenCalledWith(row)
    expect(covers).toEqual([
      'https://image.tmdb.org/t/p/w342/f.jpg',
      '/api/logo-proxy?url=http%3A%2F%2Fpainel.exemplo.invalid%2Fp.jpg',
      'https://img.exemplo.invalid/q.jpg',
    ])
  })

  it('seção só de addon não consulta o catálogo próprio', async () => {
    vi.mocked(fetchAddonCatalog).mockResolvedValue(addonPage(['https://img.exemplo.invalid/1.jpg']))
    const covers = await loadSectionCovers(section({ rows: 2 }), { addon: 'x', type: 'anime', id: 'top' })
    expect(fetchVodSeries).not.toHaveBeenCalled()
    expect(fetchVodMovies).not.toHaveBeenCalled()
    expect(covers).toEqual(['https://img.exemplo.invalid/1.jpg'])
  })

  it('fonte que falha só deixa de contribuir; sem fileira, fica com o que tem', async () => {
    vi.mocked(fetchVodSeries).mockRejectedValue(new Error('HTTP 500'))
    vi.mocked(fetchAddonCatalog).mockRejectedValue(new Error('addon fora do ar'))
    expect(await loadSectionCovers(section({ series: 4 }), { addon: 'x', type: 'anime', id: 'top' })).toEqual([])

    vi.mocked(fetchVodSeries).mockResolvedValue(vodPage([{ poster: '/só.jpg' }]))
    expect(await loadSectionCovers(section({ series: 4 }))).toEqual(['https://image.tmdb.org/t/p/w342/só.jpg'])
    expect(await loadSectionCovers(section({ rows: 1 }))).toEqual([])
  })
})
