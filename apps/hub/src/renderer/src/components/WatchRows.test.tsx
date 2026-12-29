import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddonMeta, fetchTracking, fetchVodEpisodes, fetchWatchlist } from '@/api/client'
import { AppContext } from '@/context/AppContext'
import { takeAddonTitle } from '@/lib/cinemaIntent'
import type { VodProgress } from '@/lib/library'
import { MAX_NEXT_SERIES, NEXT_CONCURRENCY, nextEpisodes, waitingSeries } from '@/lib/nextEpisodes'
import { forgetServices } from '@/lib/tracking'
import type { TitleRef } from '@/types'
import { makeAppContext } from '../../test/appContext'
import { NextEpisodesRow, WatchlistRow } from './WatchRows'

vi.mock('@/api/client', () => ({
  fetchAddonMeta: vi.fn(), fetchTracking: vi.fn(), fetchVodEpisodes: vi.fn(), fetchWatchlist: vi.fn(), fetchVodSources: vi.fn(), listImage: (url: string) => url,
}))

const entry = (ref: TitleRef | undefined, updatedAt: number, extra: Partial<VodProgress> = {}): VodProgress => ({
  channel: { id: `e${updatedAt}`, title: 'Episódio', url: '', logo: 'https://img.example.test/a.jpg', group: '', source: '', quality: 'HD', tvg_id: '', title_ref: ref },
  position: 95, duration: 100, updatedAt, finished: true, ...extra,
})
const vod = (season: number, episode: number): TitleRef => ({ series_id: 's1', series_title: 'Maré', season, episode })
const item = (season: number | undefined, episode: number) => ({
  id: `vod_${season ?? 0}_${episode}`, title: `Maré E${episode}`, episode_title: `Nome ${episode}`, season, episode, url: `https://v.example.test/${episode}.mp4`,
  logo: '', source: '', genre: '', country: '', language: '',
})
const catalog = (seasons: Record<number, ReturnType<typeof item>[]>) => vi.mocked(fetchVodEpisodes).mockImplementation(async (_id, season) => ({
  ok: true, available: true, season, items: seasons[season!] ?? [], seasons: Object.keys(seasons).map(value => ({ season: Number(value), episode_count: 1 })), series: { id: 's1', title: 'mare', meta: { title: 'Maré' } },
}) as never)
const labels = async (progress: Record<string, VodProgress>) => (await nextEpisodes(waitingSeries(progress), 1_800_000_000_000)).map(found => found.label)

beforeEach(() => {
  forgetServices()
  for (const mock of [fetchAddonMeta, fetchTracking, fetchVodEpisodes, fetchWatchlist]) vi.mocked(mock).mockReset()
})

describe('próximo episódio', () => {
  it('é o seguinte ao último visto, inclusive na outra temporada', async () => {
    catalog({ 1: [item(1, 1), item(1, 2)], 3: [item(undefined, 2), item(undefined, 1)] })
    expect(await labels({ a: entry(vod(1, 1), 1) })).toEqual(['T1E2 · Nome 2'])
    expect(await labels({ a: entry(vod(1, 1), 1), b: entry(vod(1, 2), 2) })).toEqual(['T3E1 · Nome 1'])
    expect(await labels({ a: entry(vod(3, 2), 1) })).toEqual([])
  })

  it('não repete o que está em "Continuar assistindo"', async () => {
    catalog({ 1: [item(1, 1), item(1, 2)], 2: [item(2, 1)] })
    const open = { finished: false, position: 40 }
    // Parou no meio do último: a série já está lá.
    expect(waitingSeries({ a: entry(vod(1, 1), 1), b: entry(vod(1, 2), 2, open) })).toEqual([])
    // Reviu o primeiro, e o segundo segue em andamento.
    expect(await labels({ a: entry(vod(1, 1), 3), b: entry(vod(1, 2), 2, open) })).toEqual([])
    // Um episódio largado antes não impede o seguinte ao último visto.
    expect(await labels({ a: entry(vod(1, 1), 1, open), b: entry(vod(1, 2), 2) })).toEqual(['T2E1 · Nome 1'])
  })

  it('ignora filme, excluído e episódio sem número, e limita as consultas', () => {
    expect(waitingSeries({ a: entry(undefined, 1), b: entry(vod(1, 1), 2, { deleted: true }), c: entry({ series_id: 's' }, 3) })).toEqual([])
    const many = Object.fromEntries(Array.from({ length: 20 }, (_, i) => [i, entry({ ...vod(1, 1), series_id: `s${i}` }, i)]))
    expect(waitingSeries(many)).toHaveLength(MAX_NEXT_SERIES)
    expect(waitingSeries(many)[0].id).toBe('s19')
  })

  it('oito finais de temporada custam 16 pedidos, no máximo três ao mesmo tempo', async () => {
    let open = 0
    let peak = 0
    vi.mocked(fetchVodEpisodes).mockImplementation(async (id, season) => {
      peak = Math.max(peak, open += 1)
      await new Promise(done => setTimeout(done, 1))
      open -= 1
      return { ok: true, available: true, season, items: [item(season, 1)], seasons: [{ season: 1, episode_count: 1 }, { season: 2, episode_count: 1 }], series: { id, title: id } } as never
    })
    const many = Object.fromEntries(Array.from({ length: 20 }, (_, i) => [i, entry({ ...vod(1, 1), series_id: `s${i}` }, i)]))
    const found = await nextEpisodes(waitingSeries(many))
    expect(fetchVodEpisodes).toHaveBeenCalledTimes(2 * MAX_NEXT_SERIES)
    expect(peak).toBe(NEXT_CONCURRENCY)
    // A resposta mais rápida não muda a ordem da fileira.
    expect(found.map(next => next.playback[0].title_ref?.series_id)).toEqual(['s19', 's18', 's17', 's16', 's15', 's14', 's13', 's12'])
  })

  it('no addon vem da ficha, sem episódio que ainda não foi ao ar', async () => {
    const video = (episode: number, released = '') => ({ id: `tt1:1:${episode}`, title: '', season: 1, episode, released, thumbnail: '' })
    const ref = { ...vod(1, 1), series_id: 'tt1', addon_type: 'series' }
    vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: true, meta: { name: 'Maré', poster: '', videos: [video(3), video(2)] } } as never)
    const [found] = await nextEpisodes(waitingSeries({ a: entry(ref, 1) }))
    expect(found.label).toBe('T1E2 · Episódio 2')
    expect(found.playback[0]).toMatchObject({ id: 'addon:episode:tt1:1:2', url: '', title_ref: { season: 1, episode: 2, series_id: 'tt1' } })
    vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: true, meta: { name: 'Maré', videos: [video(2, '2100-01-01T00:00:00Z')] } } as never)
    expect(await labels({ a: entry(ref, 1) })).toEqual([])
    vi.mocked(fetchAddonMeta).mockRejectedValue(new Error('HTTP 502'))
    expect(await labels({ a: entry(ref, 1) })).toEqual([])
  })
})

describe('NextEpisodesRow', () => {
  it('mostra o episódio, toca e some quando ele é visto', async () => {
    catalog({ 1: [item(1, 1), item(1, 2)] })
    const onPlay = vi.fn()
    const view = (titleProgress?: Record<string, VodProgress>) => <AppContext.Provider value={makeAppContext({ titleProgress })}><NextEpisodesRow onPlay={onPlay} /></AppContext.Provider>
    const { rerender } = render(view())
    expect(screen.queryByRole('region')).toBeNull()
    rerender(view({ a: entry(vod(1, 1), 1) }))
    await userEvent.click(await screen.findByRole('button', { name: 'Assistir Maré, T1E2 · Nome 2' }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'vod_1_2', title_ref: expect.objectContaining({ series_id: 's1', episode: 2 }) }))
    // Outra posição gravada não refaz a consulta.
    rerender(view({ a: entry(vod(1, 1), 1), m: entry(undefined, 5) }))
    expect(fetchVodEpisodes).toHaveBeenCalledTimes(1)
    rerender(view({ a: entry(vod(1, 1), 1), b: entry(vod(1, 2), 2) }))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Próximos episódios' })).toBeNull())
  })
})

describe('WatchlistRow', () => {
  const account = (id: string) => ({ id, connected: true, enabled: true }) as never
  it('junta as contas sem repetir e abre a ficha do addon', async () => {
    vi.mocked(fetchTracking).mockResolvedValue({ ok: true, services: [account('trakt'), account('simkl'), account('fora')] })
    const lua = { kind: 'movie' as const, title: 'Lua', year: 2020, imdb: 'tt1234567', tmdb: null }
    vi.mocked(fetchWatchlist).mockResolvedValueOnce({ ok: true, items: [lua, { ...lua, title: 'Sem id', imdb: '' }] })
      .mockResolvedValueOnce({ ok: true, items: [lua, { ...lua, kind: 'series', title: 'Maré', year: null, imdb: 'tt7654321' }] })
      .mockRejectedValueOnce(new Error('HTTP 502'))
    render(<WatchlistRow />)
    await userEvent.click(await screen.findByRole('button', { name: 'Abrir Maré' }))
    expect(takeAddonTitle()).toMatchObject({ id: 'tt7654321', type: 'series', name: 'Maré' })
    expect(screen.getAllByRole('button')).toHaveLength(2)
    expect(screen.getByText('Filme · 2020')).toBeInTheDocument()
  })

  it('sem conta conectada, nada aparece nem é pedido', async () => {
    vi.mocked(fetchTracking).mockResolvedValue({ ok: true, services: [] })
    const { container } = render(<WatchlistRow />)
    await waitFor(() => expect(fetchTracking).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
    expect(fetchWatchlist).not.toHaveBeenCalled()
  })
})
