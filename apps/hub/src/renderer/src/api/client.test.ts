import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  apiPlay,
  backendHost,
  fetchBackendState,
  fetchChannels,
  fetchKodiStatus,
  getConfig,
  proxyUrl,
  saveConfig,
} from './client'

function okJson(payload: unknown) {
  return {
    ok: true,
    json: vi.fn().mockResolvedValue(payload),
  }
}

describe('api client', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    window.electron = undefined
  })

  it('monta querystring e envia token de controle quando disponível', async () => {
    window.electron = { controlToken: 'secret-token' } as Window['electron']
    fetchMock.mockResolvedValue(okJson({ ok: true, total: 0, offset: 20, limit: 40, channels: [] }))

    await fetchChannels({ category: 'esportes', q: 'ESPN Brasil', limit: 40, offset: 20 })

    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8472/api/channels?category=esportes&q=ESPN+Brasil&limit=40&offset=20',
      { headers: { 'X-IPTV-Control-Token': 'secret-token' }, credentials: 'include' },
    )
  })

  it('posta payloads JSON nos endpoints de ação e config', async () => {
    // Modo Electron: endpoints POST usam a URL absoluta do backend.
    window.electron = {} as Window['electron']
    fetchMock.mockResolvedValue(okJson({ ok: true, bytes: 12 }))

    await apiPlay('http://stream.test/live.m3u8', 'Canal Teste')
    await saveConfig('filters', 'linha1\n')

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      'http://127.0.0.1:8472/api/play',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ url: 'http://stream.test/live.m3u8', title: 'Canal Teste' }),
      },
    )
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      'http://127.0.0.1:8472/api/config/save',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ name: 'filters', content: 'linha1\n' }),
      },
    )
  })

  it('propaga erro HTTP de chamadas GET', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 503, json: vi.fn() })

    await expect(fetchKodiStatus()).rejects.toThrow('HTTP 503')
  })

  it('recusa um backend antigo sem o contrato de operações', async () => {
    fetchMock.mockResolvedValue(okJson({
      ok: true,
      api_version: 1,
      capabilities: [],
      mpv: { running: false, socket: '' },
      dashboard: '',
      hls_proxy: true,
    }))

    await expect(fetchBackendState()).rejects.toThrow('Backend incompatível')
  })

  it('aceita um backend com cancelamento de job escopado', async () => {
    fetchMock.mockResolvedValue(okJson({
      ok: true,
      api_version: 2,
      capabilities: ['scoped_job_control'],
      mpv: { running: false, socket: '' },
      dashboard: '',
      hls_proxy: true,
    }))

    await expect(fetchBackendState()).resolves.toMatchObject({ api_version: 2 })
  })

  it('encaminha AbortSignal nas consultas de bootstrap', async () => {
    window.electron = {} as Window['electron']
    const controller = new AbortController()
    fetchMock.mockResolvedValue(okJson({
      ok: true,
      api_version: 2,
      capabilities: ['scoped_job_control'],
      mpv: { running: false, socket: '' },
      dashboard: '',
      hls_proxy: true,
    }))

    await fetchBackendState(controller.signal)

    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8472/api/state',
      { headers: {}, credentials: 'include', signal: controller.signal },
    )
  })

  it('lê configs whitelisted pelo nome e monta URL iptv:// escapada', async () => {
    // Modo Electron: renderer em origem própria fala com o backend por URL
    // absoluta e roteia streams pelo handler nativo iptv://.
    window.electron = {} as Window['electron']
    fetchMock.mockResolvedValue(okJson({ ok: true, name: 'sources', format: 'text', content: 'a|b' }))

    await expect(getConfig('sources')).resolves.toMatchObject({ ok: true, name: 'sources' })
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8472/api/config/sources',
      { headers: {}, credentials: 'include' },
    )
    expect(proxyUrl('http://x.test/a b.m3u8?token=1&v=2')).toBe(
      'iptv://stream?url=http%3A%2F%2Fx.test%2Fa%20b.m3u8%3Ftoken%3D1%26v%3D2',
    )
  })

  it('modo web (PWA): URLs relativas e proxies HTTP quando sem window.electron', async () => {
    // window.electron já é undefined pelo beforeEach → modo navegador/iPad.
    fetchMock.mockResolvedValue(okJson({ ok: true, name: 'filters', content: 'x' }))

    await expect(getConfig('filters')).resolves.toMatchObject({ ok: true, name: 'filters' })
    expect(fetchMock).toHaveBeenCalledWith('/api/config/filters', { headers: {}, credentials: 'include' })
    expect(proxyUrl('http://x.test/globo.m3u8')).toBe('/hls-proxy?url=http%3A%2F%2Fx.test%2Fglobo.m3u8')
    expect((await import('./client')).hlsTsProxyUrl('http://x.test/live.ts')).toBe(
      '/stream-transcode?url=http%3A%2F%2Fx.test%2Flive.ts',
    )
    expect((await import('./client')).hlsTranscodeProxyUrl('http://x.test/live.ts')).toBe(
      '/stream-transcode?url=http%3A%2F%2Fx.test%2Flive.ts',
    )
  })

  it('backendHost: padrão do Electron ou host da própria página no navegador', () => {
    window.electron = {} as Window['electron']
    expect(backendHost()).toBe('127.0.0.1:8472')

    window.electron = undefined
    expect(backendHost()).toBe(window.location.host)
  })
})
