import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/client'
import type { Channel, ChannelVariant, VodItem, VodSeries, VodSource } from '@/types'
import { asChannel, episodeLabel, episodeRef, MAX_SOURCE_IDS, progressEntry, resumeVod, vodPlayback, withProgress } from './vod'

vi.mock('@/api/client', () => ({ fetchVodSources: vi.fn() }))

const source = (id: string, extra: Partial<VodSource> = {}): VodSource => ({
  id, title: 'Filme', url: `https://${id}.example.test/a.mp4`, source: id, quality: 'HD', language: '', ...extra,
} as VodSource)

const movie = {
  id: 'vod_a', title: 'Filme', url: 'https://vod_a.example.test/a.mp4', genre: 'Drama', logo: 'capa.jpg',
  source: 'vod_a', language: 'pt', country: 'BR', quality: 'FHD',
} as VodItem

const saved = asChannel(movie, 'movie') as Channel

describe('episodeLabel', () => {
  it('usa o nome, depois o número e, no servidor antigo, o título', () => {
    const item = { ...movie, title: 'Série S01E02', episode: 2 }
    expect(episodeLabel({ ...item, episode_title: 'A Ilha' })).toBe('A Ilha')
    expect(episodeLabel({ ...item, episode_title: null })).toBe('Episódio 2')
    expect(episodeLabel({ ...item, episode_title: null, episode: null })).toBe('Série S01E02')
    expect(episodeLabel(item)).toBe('Série S01E02')
  })
})

describe('episodeRef', () => {
  it('leva a série, o número e os ids públicos dela', () => {
    const series = { id: 's1', title: 'serie crua', meta: { title: 'Maré', imdb_id: 'tt7654321', tmdb_id: 9 } } as VodSeries
    const ref = episodeRef(series, { ...movie, season: 1, episode: 2 })
    expect(ref).toEqual({ series_id: 's1', series_title: 'Maré', season: 1, episode: 2, imdb: 'tt7654321', tmdb: 9 })
    expect(vodPlayback(movie, 'episode', undefined, ref)[0].title_ref).toEqual(ref)
    expect(episodeRef({ ...series, meta: null }, movie)).toEqual({ series_id: 's1', series_title: 'serie crua' })
    expect(asChannel({ ...movie, meta: series.meta }, 'movie').title_ref).toEqual({ imdb: 'tt7654321', tmdb: 9 })
  })
})

describe('vodPlayback', () => {
  it('entrega só o canal quando o título tem uma fonte', () => {
    expect(vodPlayback(movie, 'movie')).toEqual([asChannel(movie, 'movie')])
    expect(vodPlayback({ ...movie, sources: [source('vod_a')] }, 'movie')).toHaveLength(1)
    expect(asChannel({ ...movie, quality: 'CAM', genre: '' }, 'episode')).toMatchObject({
      quality: 'HD', group: 'Cinema', catalog: { kind: 'episode' },
    })
  })

  it('leva todas as fontes na ordem do servidor, com um progresso só', () => {
    const item = {
      ...movie,
      sources: [
        source('vod_a', { audio: 'dublado', quality: 'FHD' }),
        source('vod_b', { audio: 'legendado', quality: '' }),
        source('vod_c', { quality: '', title: 'Filme (cópia)', headers: { Referer: 'https://x.test/' } }),
      ],
    }
    const [first, variants] = vodPlayback(item, 'movie')
    expect(first.id).toBe('vod_a')
    expect(variants?.map(v => v.id)).toEqual(['vod_a', 'vod_b', 'vod_c'])
    expect(variants?.map(v => v.label)).toEqual(['Dublado · FHD', 'Legendado', 'Filme (cópia)'])
    expect(variants?.map(v => v.progress_key)).toEqual(['vod_a', 'vod_a', 'vod_a'])
    // Cada fonte leva a própria URL e os próprios cabeçalhos.
    expect(variants?.[2]).toMatchObject({ url: 'https://vod_c.example.test/a.mp4', headers: { Referer: 'https://x.test/' } })
    expect(variants?.[0].headers).toBeUndefined()

    // A fonte escolhida na ficha toca primeiro; as outras seguem de reserva.
    expect(vodPlayback(item, 'movie', 'vod_c')[0].id).toBe('vod_c')
  })
})

describe('withProgress', () => {
  const point = (channel: Partial<Channel>, updatedAt: number) => ({ channel: { ...saved, ...channel }, position: 60, duration: 600, updatedAt })
  const [first, variants] = vodPlayback({ ...movie, sources: ['vod_a', 'vod_b', 'vod_c'].map(id => source(id)) }, 'movie')

  it('continua do registro mais recente de qualquer uma das fontes', () => {
    const [channel, sources] = withProgress(first, variants, [point({ id: 'vod_z' }, 3), point({ id: 'vod_b' }, 2), point({ id: 'vod_a' }, 1)])
    expect(channel.progress_key).toBe('vod_b')
    expect(sources?.map(v => v.progress_key)).toEqual(['vod_b', 'vod_b', 'vod_b'])
    expect(channel.source_ids).toEqual(['vod_a', 'vod_c'])
    // Título sem nada salvo começa com a própria chave.
    expect(withProgress(first, variants, [])[0].progress_key).toBe('vod_a')
  })

  it('acha o registro por qualquer fonte guardada, quando a do título e a que tocou saíram', () => {
    const gone = [point({ id: 'vod_velha', source_ids: ['vod_tocou', 'vod_c'] }, 1)]
    expect(withProgress(first, variants, gone)[0].progress_key).toBe('vod_velha')
    expect(withProgress({ ...saved, id: 'vod_c' }, undefined, gone)).toEqual([{ ...saved, id: 'vod_c', progress_key: 'vod_velha' }])
  })

  it('não toca em canal nem em título de addon e limita as fontes guardadas', () => {
    const live = { ...saved, id: 'espn' }
    const addon = { ...saved, id: 'addon:tt1#1', progress_key: 'addon:movie:tt1' }
    expect(withProgress(live, undefined, [point({ id: 'espn' }, 1)])).toEqual([live])
    expect(withProgress(addon, [addon as ChannelVariant], [])).toEqual([addon, [addon]])
    const many = Array.from({ length: 12 }, (_, i) => ({ ...saved, id: `vod_${i}`, label: '' }) as ChannelVariant)
    expect(withProgress(many[0], many, [])[0].source_ids).toHaveLength(MAX_SOURCE_IDS)
  })
})

describe('progressEntry', () => {
  it('grava o título com a fonte que tocou na frente das outras', () => {
    expect(progressEntry(saved)).toBe(saved)
    expect(progressEntry({ ...saved, id: 'vod_c', progress_key: 'vod_a', source_ids: ['vod_b', 'vod_c'] }))
      .toMatchObject({ id: 'vod_a', source_ids: ['vod_c', 'vod_b'] })
    // Stream de addon não é procurado no catálogo: só a chave importa.
    expect(progressEntry({ ...saved, id: 'addon:tt1#1', progress_key: 'addon:movie:tt1' })).not.toHaveProperty('source_ids')
  })
})

describe('resumeVod', () => {
  beforeEach(() => vi.mocked(api.fetchVodSources).mockReset())
  afterEach(() => vi.useRealTimers())

  it('não consulta o catálogo para título de addon', async () => {
    const addon = { ...saved, id: 'addon:x:tt1' }
    expect(await resumeVod(addon)).toEqual([addon])
    expect(api.fetchVodSources).not.toHaveBeenCalled()
  })

  it('troca a URL salva pelas fontes atuais e mantém o progresso', async () => {
    vi.mocked(api.fetchVodSources).mockResolvedValue({ ok: true, items: [source('vod_b', { audio: 'dublado' }), source('vod_a')] })
    const [first, variants] = await resumeVod(saved)
    // A URL que o usuário via continua na frente enquanto existir.
    expect(first).toMatchObject({ id: 'vod_a', progress_key: 'vod_a', title: 'Filme', logo: 'capa.jpg' })
    expect(variants?.map(v => v.id)).toEqual(['vod_a', 'vod_b'])

    // Recente gravado de outra fonte: a chave do progresso é a que ele traz.
    expect((await resumeVod({ ...saved, id: 'vod_b', progress_key: 'vod_a' }))[0].progress_key).toBe('vod_a')

    vi.mocked(api.fetchVodSources).mockResolvedValue({ ok: true, items: [source('vod_b')] })
    const only = await resumeVod(saved)
    expect(only).toHaveLength(1)
    expect(only[0]).toMatchObject({ id: 'vod_b', url: 'https://vod_b.example.test/a.mp4', progress_key: 'vod_a' })
  })

  it('acha o título por outra fonte guardada quando o id dele saiu do catálogo', async () => {
    vi.mocked(api.fetchVodSources)
      .mockRejectedValueOnce(new Error('HTTP 404'))
      .mockRejectedValueOnce(new Error('HTTP 404'))
      .mockResolvedValueOnce({ ok: true, items: [source('vod_c'), source('vod_b')] })
    const [first, variants] = await resumeVod({ ...saved, source_ids: ['vod_x', 'vod_b'], url: source('vod_b').url })
    expect(first).toMatchObject({ id: 'vod_b', progress_key: 'vod_a' })
    expect(variants?.map(v => v.id)).toEqual(['vod_b', 'vod_c'])
    expect(vi.mocked(api.fetchVodSources).mock.calls.map(([id]) => id)).toEqual(['vod_a', 'vod_x', 'vod_b'])
  })

  it('toca o que estava salvo quando o servidor falha, não acha ou demora', async () => {
    vi.mocked(api.fetchVodSources).mockRejectedValueOnce(new Error('HTTP 404'))
    expect(await resumeVod(saved)).toEqual([saved])
    vi.mocked(api.fetchVodSources).mockResolvedValueOnce({ ok: false, items: [] })
    expect(await resumeVod(saved)).toEqual([saved])

    vi.useFakeTimers()
    vi.mocked(api.fetchVodSources).mockImplementationOnce((_id, signal) => new Promise((_resolve, reject) => {
      signal?.addEventListener('abort', () => reject(new Error('aborted')))
    }))
    const pending = resumeVod(saved)
    await vi.advanceTimersByTimeAsync(2500)
    expect(await pending).toEqual([saved])
  })
})
