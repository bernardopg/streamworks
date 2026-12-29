import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddonStreams } from '@/api/client'
import type { AddonStream } from '@/api/client'
import type { Channel } from '@/types'
import { addonItem, addonPlayback, needsAddonStreams } from './addonPlayback'
import { bingeGroupFor, rememberBingeGroup } from './addonPreferences'

vi.mock('@/api/client', () => ({ fetchAddonStreams: vi.fn() }))

const saved = (id: string, extra: Partial<Channel> = {}): Channel => ({
  id, title: 'Maré · T1E2', url: '', logo: 'capa', group: 'Addons', source: '', quality: 'HD', tvg_id: id, ...extra,
})
const stream = (extra: Partial<AddonStream> = {}) => ({
  addon: 'a', addon_name: 'Cinema', kind: 'url', name: 'HD', title: '', url: 'https://v.example.test/1.mp4', headers: {}, playable: true, subtitles: [], quality: 'HD', ...extra,
}) as AddonStream
const answer = (streams: AddonStream[]) => vi.mocked(fetchAddonStreams).mockResolvedValue({ ok: true, streams, addons: [] })

beforeEach(() => { localStorage.clear(); vi.mocked(fetchAddonStreams).mockReset() })

describe('addonPlayback', () => {
  const episode = saved('addon:episode:tt1:1:2', { title_ref: { series_id: 'tt1', series_title: 'Maré', season: 1, episode: 2, addon_type: 'anime' } })

  it('pede os streams de agora pelo id e segue a fonte do episódio anterior', async () => {
    rememberBingeGroup('tt1', 'grupo-1')
    answer([stream({ playable: false }), stream({ binge_group: 'grupo-2' }), stream({ url: 'https://v.example.test/2.mp4' })])
    const [channel, variants] = (await addonPlayback(episode))!
    expect(fetchAddonStreams).toHaveBeenCalledWith('anime', 'tt1:1:2', expect.any(AbortSignal), [], { audio: '', binge: 'grupo-1' })
    expect(channel).toMatchObject({ url: 'https://v.example.test/1.mp4', progress_key: 'addon:episode:tt1:1:2', title_ref: episode.title_ref })
    expect(variants).toHaveLength(2)
    expect(bingeGroupFor('tt1')).toBe('grupo-2')
  })

  it('um stream só não oferece troca; nenhum, falha ou outro tipo de título devolve null', async () => {
    answer([stream()])
    expect(await addonPlayback(saved('addon:movie:tt9'))).toHaveLength(1)
    expect(vi.mocked(fetchAddonStreams).mock.calls[0].slice(0, 2)).toEqual(['movie', 'tt9'])
    answer([])
    expect(await addonPlayback(saved('addon:episode:tt1:1:1'))).toBeNull()
    vi.mocked(fetchAddonStreams).mockRejectedValue(new Error('HTTP 502'))
    expect(await addonPlayback(episode)).toBeNull()
    expect(await addonPlayback(saved('vod_a'))).toBeNull()
  })

  it('AceStream nunca é a escolha automática (ADD-21)', async () => {
    const ace = stream({ kind: 'acestream', url: undefined, playable: false, ace_id: 'c'.repeat(40), resolver: { service: 'acestream', name: 'AceStream', cached: null } })
    answer([ace, stream()])
    const [channel, variants] = (await addonPlayback(episode))!
    expect(channel.url).toBe('https://v.example.test/1.mp4')
    expect(variants!.map(variant => variant.resolver?.kind)).toEqual([undefined, 'acestream'])
    answer([ace])
    expect(await addonPlayback(episode)).toBeNull()
  })

  it('só pede streams quando não há URL guardada', () => {
    expect(needsAddonStreams(episode)).toBe(true)
    expect(needsAddonStreams({ ...episode, url: 'https://v.example.test/1.mp4' })).toBe(false)
    expect(needsAddonStreams(saved('vod_a'))).toBe(false)
  })

  it('a ficha é a da série, ou a do próprio filme', () => {
    expect(addonItem(episode)).toMatchObject({ id: 'tt1', type: 'anime', name: 'Maré' })
    expect(addonItem(saved('addon:movie:tt9'))).toMatchObject({ id: 'tt9', type: 'movie', name: 'Maré · T1E2' })
    expect(addonItem(saved('vod_a'))).toBeNull()
  })
})
