import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as client from './client'

// T2-CORE-UI: cada função pública monta a rota/método certos e propaga erros.

function okJson(payload: unknown) {
  return { ok: true, status: 200, json: vi.fn().mockResolvedValue(payload) }
}

describe('rotas do cliente HTTP', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    fetchMock.mockResolvedValue(okJson({ ok: true }))
    vi.stubGlobal('fetch', fetchMock)
    window.electron = undefined
  })

  const path = (call = 0) => String(fetchMock.mock.calls[call][0]).replace(/^https?:\/\/[^/]+/, '')
  const init = (call = 0) => fetchMock.mock.calls[call][1] as RequestInit
  const body = (call = 0) => JSON.parse(String(init(call).body))

  it.each([
    ['fetchCategoryBrands', () => client.fetchCategoryBrands('esportes & lutas'), '/api/category-brands?category=esportes%20%26%20lutas&playlists=functional'],
    ['fetchVodSummary', () => client.fetchVodSummary(), '/api/vod/summary?view=titles'],
    ['fetchVodSources', () => client.fetchVodSources('vod_a/b'), '/api/vod/sources?id=vod_a%2Fb'],
    ['fetchVodMovies vazio', () => client.fetchVodMovies(), '/api/vod/movies?view=titles'],
    ['fetchVodMovies A–Z', () => client.fetchVodMovies({ sort: 'title' }), '/api/vod/movies?sort=title&view=titles'],
    ['fetchVodMovies filtros', () => client.fetchVodMovies({ q: 'a', country: 'br', genre: 'Drama', limit: 10, offset: 0 }), '/api/vod/movies?q=a&country=br&genre=Drama&limit=10&offset=0&view=titles'],
    ['fetchVodRecordings', () => client.fetchVodRecordings({ limit: 5 }), '/api/vod/recordings?limit=5'],
    ['fetchVodSeries', () => client.fetchVodSeries({ offset: 20 }), '/api/vod/series?offset=20&view=titles'],
    ['fetchVodEpisodes', () => client.fetchVodEpisodes('a/b'), '/api/vod/series/a%2Fb/episodes?view=titles'],
    ['fetchVodEpisodes temporada', () => client.fetchVodEpisodes('x', 2), '/api/vod/series/x/episodes?season=2&view=titles'],
    ['fetchOperationsOverview', () => client.fetchOperationsOverview(), '/api/operations/overview'],
    ['fetchRunHistory', () => client.fetchRunHistory(5), '/api/run-history?limit=5'],
    ['fetchRunHistory padrão', () => client.fetchRunHistory(), '/api/run-history?limit=30'],
    ['fetchGuide', () => client.fetchGuide(['a.br', 'b.br']), '/api/guide?ids=a.br%2Cb.br'],
    ['fetchPreferences', () => client.fetchPreferences(), '/api/preferences'],
    ['listDevices', () => client.listDevices(), '/api/devices'],
    ['fetchTracking', () => client.fetchTracking(), '/api/tracking'],
    ['fetchWatchlist', () => client.fetchWatchlist('trakt'), '/api/tracking/watchlist?service=trakt'],
    ['exportLibrary', () => client.exportLibrary(), '/api/library/export'],
    ['getRuntimeSettings', () => client.getRuntimeSettings(), '/api/runtime-settings'],
  ])('%s faz GET na rota certa', async (_name, call, expected) => {
    await call()
    expect(path()).toBe(expected)
    expect(init().method ?? 'GET').toBe('GET')
  })

  it('só o pedido de quem está fechando a página usa keepalive', async () => {
    await client.saveProgress({}, true)
    expect(init().keepalive).toBe(true)
  })

  it('sendScrobble manda o evento inteiro, sem keepalive por padrão', async () => {
    const event = { action: 'stop' as const, key: 'm', session: 'sessao-1', progress: { updated_at: 1 } }
    await client.sendScrobble(event)
    expect(path()).toBe('/api/tracking/scrobble')
    expect(body()).toEqual(event)
    expect(init().keepalive).toBeUndefined()
  })

  it.each([
    ['activateRun', () => client.activateRun('r1'), '/api/run-history/activate', { run_id: 'r1' }],
    ['savePreferences', () => client.savePreferences({ updated_at: 1, favorites: [], history: [], vod_progress: {} }), '/api/preferences', { preferences: { updated_at: 1, favorites: [], history: [], vod_progress: {} } }],
    ['saveProgress', () => client.saveProgress({ m: { updated_at: 1 } }), '/api/preferences', { progress: { m: { updated_at: 1 } } }],
    ['connectTracking', () => client.connectTracking('trakt'), '/api/tracking/connect', { service: 'trakt' }],
    ['pollTracking', () => client.pollTracking('trakt'), '/api/tracking/poll', { service: 'trakt' }],
    ['updateTracking', () => client.updateTracking('trakt', false), '/api/tracking/update', { service: 'trakt', enabled: false }],
    ['cancelTracking', () => client.cancelTracking('trakt'), '/api/tracking/cancel', { service: 'trakt' }],
    ['savePreferences com a revisão lida', () => client.savePreferences({ updated_at: 1, favorites: [], history: [], vod_progress: {} }, 'r1'), '/api/preferences', { preferences: { updated_at: 1, favorites: [], history: [], vod_progress: {} }, revision: 'r1' }],
    ['disconnectTracking', () => client.disconnectTracking('trakt'), '/api/tracking/disconnect', { service: 'trakt' }],
    ['importLibrary só confere', () => client.importLibrary({ a: 1 }), '/api/library/import', { document: { a: 1 }, apply: false }],
    ['createDevice', () => client.createDevice('TV'), '/api/devices', { label: 'TV', scopes: ['catalog', 'preferences'] }],
    ['createDevice escopos', () => client.createDevice('TV', ['catalog']), '/api/devices', { label: 'TV', scopes: ['catalog'] }],
    ['revokeDevice', () => client.revokeDevice('abc'), '/api/devices/revoke', { id: 'abc' }],
    ['saveRuntimeSettings', () => client.saveRuntimeSettings({ A: '1' }), '/api/runtime-settings', { env: { A: '1' } }],
  ])('%s faz POST com o corpo certo', async (_name, call, expected, payload) => {
    await call()
    expect(path()).toBe(expected)
    expect(init().method).toBe('POST')
    expect(body()).toEqual(payload)
  })

  it('envia o token de controle do Electron', async () => {
    window.electron = { controlToken: 'tok' } as unknown as typeof window.electron
    await client.listDevices()
    expect((init().headers as Record<string, string>)['X-IPTV-Control-Token']).toBe('tok')
  })

  it('lookupChannelGroups deduplica, ignora vazio e expande grupos compactos', async () => {
    expect(await client.lookupChannelGroups(['', ''])).toEqual({})
    expect(fetchMock).not.toHaveBeenCalled()
    const variant = { id: 'v', title: 'T', url: 'u', logo: '', logo_candidates: ['l'] }
    fetchMock.mockResolvedValueOnce(okJson({ ok: true, groups: { g: { key: 'g', variants: [variant] }, h: { key: 'h' } } }))
    const groups = await client.lookupChannelGroups(['g', 'g', 'h'])
    expect(path()).toBe('/api/channel-groups/lookup?keys=g%2Ch')
    expect(groups.g.primary).toEqual(variant)
    expect(groups.g.logo_candidates).toEqual(['l'])
    expect(groups.h).toEqual({ key: 'h' })
    fetchMock.mockResolvedValueOnce(okJson({ ok: true }))
    expect(await client.lookupChannelGroups(['z'])).toEqual({})
  })

  it('lookup manda a chave com país inteira e os cards saem como o servidor mandou', async () => {
    fetchMock.mockResolvedValueOnce(okJson({ ok: true }))
    await client.lookupChannelGroups(['ESPN@US', 'ESPN'])
    expect(path()).toBe('/api/channel-groups/lookup?keys=ESPN%40US%2CESPN')
    const source = (id: string, country: string) => ({ id, title: 'ESPN', url: id, logo: '', tvg_id: id, quality: 'HD', country })
    const group = { key: 'ESPN', display_name: 'ESPN', variants: [source('br', 'BR')] }
    const american = { key: 'ESPN@US', display_name: 'ESPN', variants: [source('us', 'US')] }
    fetchMock.mockResolvedValueOnce(okJson({ ok: true, total: 2, groups: [group, american] }))
    const page = await client.fetchChannelGroups({ category: 'esportes' })
    expect(page.groups.map(item => [item.key, item.variants.map(variant => variant.id)])).toEqual([['ESPN', ['br']], ['ESPN@US', ['us']]])
    fetchMock.mockResolvedValueOnce(okJson({ ok: true, sections: [{ slug: 'esportes', live: [{ group }] }] }))
    const guide = await client.fetchGuideNow()
    expect(guide.sections[0].live[0].group.variants.map(variant => variant.id)).toEqual(['br'])
  })

  it('propaga erro HTTP com detalhe e JSON inválido', async () => {
    fetchMock.mockResolvedValueOnce({ ok: false, status: 401, json: vi.fn().mockResolvedValue({ error: 'token ausente' }) })
    await expect(client.listDevices()).rejects.toThrow('token ausente')
    fetchMock.mockResolvedValueOnce({ ok: false, status: 502, json: vi.fn().mockRejectedValue(new Error('x')) })
    await expect(client.listDevices()).rejects.toThrow('HTTP 502')
    fetchMock.mockResolvedValueOnce({ ok: true, status: 200, json: vi.fn().mockRejectedValue(new Error('x')) })
    await expect(client.listDevices()).rejects.toThrow('Resposta JSON inválida')
  })
})

describe('rotas do cliente HTTP - COV-07: filtros, configuração e addons', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    fetchMock.mockResolvedValue(okJson({ ok: true, groups: [] }))
    vi.stubGlobal('fetch', fetchMock)
    window.electron = undefined
  })

  const path = (call = 0) => String(fetchMock.mock.calls[call][0]).replace(/^https?:\/\/[^/]+/, '')
  const init = (call = 0) => fetchMock.mock.calls[call][1] as RequestInit
  const body = (call = 0) => JSON.parse(String(init(call).body))

  it('fetchChannelGroups leva todos os filtros, inclusive país vazio, e pede o formato compacto', async () => {
    await client.fetchChannelGroups({
      category: 'esportes', q: 'globo', brand: 'SporTV', sport: 'Futebol', country: '',
      genre: 'esportes', quality: 'FHD', format: 'HLS', health: 'all', adult: '1',
      sort: 'country', limit: 60, offset: 120,
    })
    const params = new URL(path(), 'http://x').searchParams
    expect(Object.fromEntries(params)).toEqual({
      category: 'esportes', q: 'globo', brand: 'SporTV', sport: 'Futebol', country: '',
      genre: 'esportes', quality: 'FHD', format: 'HLS', health: 'all', adult: '1',
      sort: 'country', limit: '60', offset: '120', compact: '1', playlists: 'functional',
    })
  })

  it('fetchChannelGroups sem filtros manda só o compacto e aceita resposta sem grupos', async () => {
    fetchMock.mockResolvedValueOnce(okJson({ ok: false }))
    const response = await client.fetchChannelGroups()
    expect(path()).toBe('/api/channel-groups?compact=1&playlists=functional')
    expect(response.groups).toBeUndefined()
  })

  it.each([
    ['fetchPlaylists', () => client.fetchPlaylists(), '/api/playlists'],
    ['getConfigItems', () => client.getConfigItems('filters'), '/api/config-items?kind=filters'],
    ['fetchAddons', () => client.fetchAddons(), '/api/addons'],
    ['fetchAddonCatalogs', () => client.fetchAddonCatalogs(), '/api/addons/catalogs'],
    ['fetchAddonCatalog', () => client.fetchAddonCatalog({ addon: 'a/b', type: 'movie', id: 'top' }), '/api/addons/catalog/a%2Fb/movie/top?remote=1'],
    ['fetchAddonCatalog página', () => client.fetchAddonCatalog({ addon: 'a', type: 'movie', id: 'top' }, { skip: 100, genre: 'Drama' }), '/api/addons/catalog/a/movie/top?remote=1&skip=100&genre=Drama'],
    ['fetchAddonCatalog busca', () => client.fetchAddonCatalog({ addon: 'a', type: 'movie', id: 'top' }, { search: 'o senhor' }), '/api/addons/catalog/a/movie/top?remote=1&q=o+senhor'],
    ['searchAddons', () => client.searchAddons('o senhor'), '/api/addons/search?q=o%20senhor&remote=1'],
    ['fetchAddonMeta', () => client.fetchAddonMeta('series', 'tt1:1'), '/api/addons/meta/series/tt1%3A1?remote=1'],
    ['fetchAddonStreams', () => client.fetchAddonStreams('movie', 'tt1'), '/api/addons/streams/movie/tt1?remote=1'],
    ['fetchAddonStreams alternativas', () => client.fetchAddonStreams('movie', 'tt1', undefined, ['tmdb:603'], { audio: 'dublado', binge: 'g1' }), '/api/addons/streams/movie/tt1?alt=tmdb%3A603&remote=1&audio=dublado&binge=g1'],
    ['fetchAddonSubtitles', () => client.fetchAddonSubtitles('movie', 'tt1'), '/api/addons/subtitles/movie/tt1'],
    ['fetchAddonSubtitles alternativas', () => client.fetchAddonSubtitles('movie', 'tt1', undefined, ['tmdb:1', 'kitsu:2']), '/api/addons/subtitles/movie/tt1?alt=tmdb%3A1&alt=kitsu%3A2'],
  ])('%s faz GET na rota certa', async (_name, call, expected) => {
    await call()
    expect(path()).toBe(expected)
    expect(init().method ?? 'GET').toBe('GET')
  })

  it.each([
    ['applyConfigItem', () => client.applyConfigItem('filters', { action: 'add', fields: { pattern: 'x' } } as never), '/api/config-items', { kind: 'filters', action: 'add', fields: { pattern: 'x' } }],
    ['createAddonList por URL', () => client.createAddonList({ kind: 'url', name: 'L', url: 'https://l.test/x.m3u' } as never), '/api/addons/lists', { kind: 'url', name: 'L', url: 'https://l.test/x.m3u' }],
    ['installAddon', () => client.installAddon('https://addon.test/manifest.json'), '/api/addons', { url: 'https://addon.test/manifest.json' }],
    ['updateAddon', () => client.updateAddon('a', { enabled: false, position: 2 }), '/api/addons/update', { id: 'a', enabled: false, position: 2 }],
    ['removeAddon', () => client.removeAddon('a'), '/api/addons/remove', { id: 'a' }],
    ['refreshAddon', () => client.refreshAddon('a'), '/api/addons/refresh', { id: 'a' }],
    ['sendAddonToTv', () => client.sendAddonToTv('KTR4X9', 'https://addon.test/manifest.json'), '/api/addons/pair/send', { code: 'KTR4X9', url: 'https://addon.test/manifest.json' }],
    ['fetchAddonPairStatus', () => client.fetchAddonPairStatus('recibo'), '/api/addons/pair/status', { receipt: 'recibo' }],
    ['configureAddon', () => client.configureAddon('a'), '/api/addons/configure', { id: 'a' }],
  ])('%s faz POST com o corpo certo', async (_name, call, expected, payload) => {
    await call()
    expect(path()).toBe(expected)
    expect(init().method).toBe('POST')
    expect(body()).toEqual(payload)
  })

  it('lista em arquivo vai como corpo M3U cru, com o guia na query', async () => {
    const file = new Blob(['#EXTM3U\n'], { type: 'audio/x-mpegurl' })
    await client.createAddonList({ kind: 'file', name: 'Minha lista', file, guide: 'https://epg.test/g.xml' } as never)
    expect(path()).toBe('/api/addons/lists/upload?name=Minha+lista&guide=https%3A%2F%2Fepg.test%2Fg.xml')
    expect(init().method).toBe('POST')
    expect(init().body).toBe(file)
    expect((init().headers as Record<string, string>)['Content-Type']).toBe('audio/x-mpegurl')

    fetchMock.mockClear()
    await client.uploadAddonList({ name: 'Sem guia', file })
    expect(path()).toBe('/api/addons/lists/upload?name=Sem+guia')
  })
})
