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
    ['fetchCategoryBrands', () => client.fetchCategoryBrands('esportes & lutas'), '/api/category-brands?category=esportes%20%26%20lutas'],
    ['fetchVodSummary', () => client.fetchVodSummary(), '/api/vod/summary'],
    ['fetchVodMovies vazio', () => client.fetchVodMovies(), '/api/vod/movies'],
    ['fetchVodMovies filtros', () => client.fetchVodMovies({ q: 'a', country: 'br', genre: 'Drama', limit: 10, offset: 0 }), '/api/vod/movies?q=a&country=br&genre=Drama&limit=10&offset=0'],
    ['fetchVodRecordings', () => client.fetchVodRecordings({ limit: 5 }), '/api/vod/recordings?limit=5'],
    ['fetchVodSeries', () => client.fetchVodSeries({ offset: 20 }), '/api/vod/series?offset=20'],
    ['fetchVodEpisodes', () => client.fetchVodEpisodes('a/b'), '/api/vod/series/a%2Fb/episodes'],
    ['fetchVodEpisodes temporada', () => client.fetchVodEpisodes('x', 2), '/api/vod/series/x/episodes?season=2'],
    ['fetchOperationsOverview', () => client.fetchOperationsOverview(), '/api/operations/overview'],
    ['fetchRunHistory', () => client.fetchRunHistory(5), '/api/run-history?limit=5'],
    ['fetchRunHistory padrão', () => client.fetchRunHistory(), '/api/run-history?limit=30'],
    ['fetchGuide', () => client.fetchGuide(['a.br', 'b.br']), '/api/guide?ids=a.br%2Cb.br'],
    ['fetchPreferences', () => client.fetchPreferences(), '/api/preferences'],
    ['listDevices', () => client.listDevices(), '/api/devices'],
    ['getRuntimeSettings', () => client.getRuntimeSettings(), '/api/runtime-settings'],
  ])('%s faz GET na rota certa', async (_name, call, expected) => {
    await call()
    expect(path()).toBe(expected)
    expect(init().method ?? 'GET').toBe('GET')
  })

  it.each([
    ['activateRun', () => client.activateRun('r1'), '/api/run-history/activate', { run_id: 'r1' }],
    ['savePreferences', () => client.savePreferences({ updated_at: 1, favorites: [], history: [], vod_progress: {} }), '/api/preferences', { preferences: { updated_at: 1, favorites: [], history: [], vod_progress: {} } }],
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

  it('propaga erro HTTP com detalhe e JSON inválido', async () => {
    fetchMock.mockResolvedValueOnce({ ok: false, status: 401, json: vi.fn().mockResolvedValue({ error: 'token ausente' }) })
    await expect(client.listDevices()).rejects.toThrow('token ausente (HTTP 401)')
    fetchMock.mockResolvedValueOnce({ ok: false, status: 502, json: vi.fn().mockRejectedValue(new Error('x')) })
    await expect(client.listDevices()).rejects.toThrow('HTTP 502')
    fetchMock.mockResolvedValueOnce({ ok: true, status: 200, json: vi.fn().mockRejectedValue(new Error('x')) })
    await expect(client.listDevices()).rejects.toThrow('Resposta JSON inválida')
  })
})
