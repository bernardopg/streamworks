import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/client'
import type { Channel, VodItem, VodSource } from '@/types'
import { asChannel, resumeVod, vodPlayback } from './vod'

vi.mock('@/api/client', () => ({ fetchVodSources: vi.fn() }))

const source = (id: string, extra: Partial<VodSource> = {}): VodSource => ({
  id, title: 'Filme', url: `https://${id}.example.test/a.mp4`, source: id, quality: 'HD', language: '', ...extra,
} as VodSource)

const movie = {
  id: 'vod_a', title: 'Filme', url: 'https://vod_a.example.test/a.mp4', genre: 'Drama', logo: 'capa.jpg',
  source: 'vod_a', language: 'pt', country: 'BR', quality: 'FHD',
} as VodItem

const saved = asChannel(movie, 'movie') as Channel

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
    expect(vodPlayback(item, 'movie', { first: 'vod_c' })[0].id).toBe('vod_c')
    // Quem já tinha progresso em outra cópia continua do mesmo ponto.
    const point = (channel: Partial<Channel>, updatedAt: number) => ({ channel: { ...saved, ...channel }, position: 60, duration: 600, updatedAt })
    expect(vodPlayback(item, 'movie', { progress: [point({ id: 'vod_z' }, 3), point({ id: 'vod_b' }, 2), point({ id: 'vod_a' }, 1)] })[0].progress_key).toBe('vod_b')
    // A fonte que dava id ao título saiu do catálogo; a que tocou ficou.
    const gone = [point({ id: 'vod_velha', source_id: 'vod_c' }, 1)]
    expect(vodPlayback(item, 'movie', { progress: gone })[0].progress_key).toBe('vod_velha')
    expect(vodPlayback({ ...movie, id: 'vod_c' }, 'movie', { progress: gone })[0].progress_key).toBe('vod_velha')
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

  it('acha o título pela fonte que tocou quando o id dele saiu do catálogo', async () => {
    vi.mocked(api.fetchVodSources)
      .mockRejectedValueOnce(new Error('HTTP 404'))
      .mockResolvedValueOnce({ ok: true, items: [source('vod_c'), source('vod_b')] })
    const [first, variants] = await resumeVod({ ...saved, source_id: 'vod_b', url: source('vod_b').url })
    expect(first).toMatchObject({ id: 'vod_b', progress_key: 'vod_a' })
    expect(variants?.map(v => v.id)).toEqual(['vod_b', 'vod_c'])
    expect(vi.mocked(api.fetchVodSources).mock.calls.map(([id]) => id)).toEqual(['vod_a', 'vod_b'])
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
