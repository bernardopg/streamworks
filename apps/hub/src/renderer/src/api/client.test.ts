import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  listImage,
  apiArchive,
  createAddonList,
  uploadAddonList,
  apiDashboard,
  apiValidateVod,
  apiFetch,
  apiKodiInstallAddon,
  apiKodiInstallInputstreams,
  apiKodiSetup,
  apiMerge,
  apiNormalize,
  apiPlay,
  apiProbe,
  apiProfiles,
  apiStop,
  apiUpdate,
  backendHost,
  cancelJob,
  fetchBackendState,
  fetchCategories,
  fetchChannelGroups,
  fetchChannels,
  fetchKodiStatus,
  fetchPlaylistStatus,
  fetchRemoteStatus,
  fetchRunInsights,
  fetchStats,
  fetchValidationPresets,
  fetchValidateStatus,
  getConfig,
  hlsTranscodeProxyUrl,
  canPlayHevc,
  resetHevcSupport,
  hlsTsProxyUrl,
  proxyUrl,
  fetchAddonStreams,
  isServerStream,
  serverStreamUrl,
  releaseAcestream,
  resolveStream,
  sendPlaybackEvents,
  saveConfig,
  startValidate,
} from './client'

function okJson(payload: unknown) {
  return {
    ok: true,
    json: vi.fn().mockResolvedValue(payload),
  }
}

function errJson(payload: unknown, status: number) {
  return {
    ok: false,
    status,
    json: vi.fn().mockResolvedValue(payload),
  }
}

describe('listImage', () => {
  it('manda só a imagem http pelo proxy do servidor', () => {
    window.electron = undefined
    expect(listImage('http://img.exemplo.invalid/a b.jpg')).toBe('/api/logo-proxy?url=http%3A%2F%2Fimg.exemplo.invalid%2Fa%20b.jpg')
    expect(listImage(' https://img.exemplo.invalid/a.jpg ')).toBe('https://img.exemplo.invalid/a.jpg')
    expect(listImage('')).toBe('')
    // ADD-10: capa de servidor remoto vem como caminho do próprio backend.
    expect(listImage('/api/addons/remote/a.0.b.c/imagem')).toBe('/api/addons/remote/a.0.b.c/imagem')
    expect(listImage(undefined)).toBe('')
    expect(listImage(null)).toBe('')
  })
})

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
        body: JSON.stringify({ url: 'http://stream.test/live.m3u8', title: 'Canal Teste', live: false }),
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

  it('envia a lista como arquivo cru, com nome e guia na consulta', async () => {
    window.electron = { controlToken: 'secret-token' } as Window['electron']
    fetchMock.mockResolvedValue(okJson({ ok: true }))
    const file = new Blob(['#EXTM3U'])
    await createAddonList({ kind: 'file', name: 'Minha lista', file: file as File, guide: 'https://g.exemplo.invalid/epg.xml' })
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8472/api/addons/lists/upload?name=Minha+lista&guide=https%3A%2F%2Fg.exemplo.invalid%2Fepg.xml',
      expect.objectContaining({ method: 'POST', body: file, headers: expect.objectContaining({ 'X-IPTV-Control-Token': 'secret-token' }) }),
    )
    await uploadAddonList({ name: 'Sem guia', file })
    expect(fetchMock.mock.calls[1][0]).toBe('http://127.0.0.1:8472/api/addons/lists/upload?name=Sem+guia')
  })

  it('propaga somente o token opaco em todos os modos Electron', () => {
    window.electron = {} as Window['electron']
    const urls = [proxyUrl('https://cdn.test/a', 'opaque'), hlsTsProxyUrl('https://cdn.test/a', 'opaque'), hlsTranscodeProxyUrl('https://cdn.test/a', false, 'opaque')]
    for (const url of urls) expect(new URL(url).searchParams.get('context')).toBe('opaque')
    window.electron = undefined
    expect(proxyUrl('https://cdn.test/a', 'opaque')).not.toContain('context=')
    expect(hlsTsProxyUrl('https://cdn.test/a', 'opaque')).not.toContain('context=')
    expect(hlsTranscodeProxyUrl('https://cdn.test/a', false, 'opaque')).not.toContain('context=')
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

  it('torrent pelo servidor: o caminho vira URL do backend e o resto não muda (ADD-08)', async () => {
    const streams = [
      { kind: 'infoHash', url: '/api/addons/torrent/b.1.9.ab/f.mp4', playable: true, p2p: true },
      { kind: 'url', url: 'https://cdn.test/a.m3u8', playable: true },
      { kind: 'infoHash', playable: false },
    ]
    fetchMock.mockResolvedValue(okJson({ ok: true, streams, addons: [] }))
    const web = await fetchAddonStreams('movie', 'tt1')
    expect(web.streams.map(item => item.url)).toEqual([`${window.location.origin}/api/addons/torrent/b.1.9.ab/f.mp4`, 'https://cdn.test/a.m3u8', undefined])
    expect(isServerStream(web.streams[0].url ?? '')).toBe(true)
    expect(isServerStream('https://cdn.test/a.m3u8')).toBe(false)

    window.electron = {} as Window['electron']
    fetchMock.mockResolvedValue(okJson({ ok: true, addons: [] }))
    expect((await fetchAddonStreams('movie', 'tt1')).streams).toEqual([])
    expect(serverStreamUrl('/api/addons/torrent/b.1.9.ab/f.mp4')).toBe('http://127.0.0.1:8472/api/addons/torrent/b.1.9.ab/f.mp4')
  })

  it('AceStream: o endereço vira URL do backend e reabrir espera a sessão anterior fechar (ADD-21)', async () => {
    const path = '/api/addons/acestream/s.1.ab/index.m3u8'
    const order: string[] = []
    let closed: () => void = () => {}
    fetchMock.mockImplementation((input: string) => {
      order.push(input)
      if (input.endsWith('/stop')) return new Promise((_done, fail) => { closed = () => fail(new Error('página fechada')) })
      return Promise.resolve(okJson({ ok: true, url: path, name: 'AceStream' }))
    })
    releaseAcestream(`${window.location.origin}${path}`)
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: 'POST', keepalive: true, body: JSON.stringify({ url: `${window.location.origin}${path}` }) })
    const resolver = { kind: 'acestream' as const, id: 'c'.repeat(40), filename: '', name: 'AceStream' }
    const asked = resolveStream(resolver, new AbortController().signal)
    await Promise.resolve()
    expect(order).toEqual(['/api/addons/acestream/stop'])
    closed()
    const found = await asked
    expect(order[1]).toBe('/api/addons/resolve')
    expect(JSON.parse(String(fetchMock.mock.calls[1][1].body))).toEqual({ kind: 'acestream', id: 'c'.repeat(40), filename: '' })
    expect(found.url).toBe(`${window.location.origin}${path}`)
    expect(isServerStream(found.url)).toBe(true)
    expect(proxyUrl(found.url)).toBe(found.url)
    fetchMock.mockReset()
  })

  it('AceStream: ao sair da página usa o beacon, menos no Electron (ADD-21)', () => {
    const beacon = vi.fn().mockReturnValueOnce(true).mockReturnValueOnce(false)
    Object.defineProperty(navigator, 'sendBeacon', { configurable: true, value: beacon })
    fetchMock.mockResolvedValue(okJson({ ok: true }))
    releaseAcestream('u', true)
    expect(beacon).toHaveBeenCalledWith('/api/addons/acestream/stop', expect.any(Blob))
    expect(fetchMock).not.toHaveBeenCalled()
    releaseAcestream('u', true)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    window.electron = {} as Window['electron']
    releaseAcestream('u', true)
    expect(beacon).toHaveBeenCalledTimes(2)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    Reflect.deleteProperty(navigator, 'sendBeacon')
  })

  it('modo web (PWA): URLs relativas e proxies HTTP quando sem window.electron', async () => {
    // window.electron já é undefined pelo beforeEach → modo navegador/iPad.
    fetchMock.mockResolvedValue(okJson({ ok: true, name: 'filters', content: 'x' }))

    await expect(getConfig('filters')).resolves.toMatchObject({ ok: true, name: 'filters' })
    expect(fetchMock).toHaveBeenCalledWith('/api/config/filters', { headers: {}, credentials: 'include' })
    expect(proxyUrl('http://x.test/globo.m3u8')).toBe('/hls-proxy?url=http%3A%2F%2Fx.test%2Fglobo.m3u8')
    // ADD-08: stream do próprio servidor não passa pelo proxy.
    expect(proxyUrl(`${window.location.origin}/api/addons/torrent/b.1.9.ab/f.mp4`)).toBe(`${window.location.origin}/api/addons/torrent/b.1.9.ab/f.mp4`)
    expect(hlsTsProxyUrl('http://x.test/live.ts')).toBe(
      '/stream-transcode?url=http%3A%2F%2Fx.test%2Flive.ts',
    )
    expect(hlsTranscodeProxyUrl('http://x.test/live.ts')).toBe(
      '/stream-transcode?url=http%3A%2F%2Fx.test%2Flive.ts',
    )
    expect(hlsTranscodeProxyUrl('http://x.test/f.mp4', true)).toBe(
      '/stream-transcode?url=http%3A%2F%2Fx.test%2Ff.mp4&vod=1',
    )
  })

  it('avisa o servidor quando o navegador decodifica HEVC, para ele copiar em vez de recodificar', () => {
    const canPlayType = vi.spyOn(HTMLMediaElement.prototype, 'canPlayType')
    const userAgent = vi.spyOn(navigator, 'userAgent', 'get')
    try {
      // iPhone: basta o player nativo.
      userAgent.mockReturnValue('Mozilla/5.0 (iPhone; CPU iPhone OS 18_6)')
      canPlayType.mockReturnValue('probably')
      resetHevcSupport()
      expect(canPlayHevc()).toBe(true)
      expect(hlsTranscodeProxyUrl('http://x.test/f.mkv', true)).toBe(
        '/stream-transcode?url=http%3A%2F%2Fx.test%2Ff.mkv&vod=1&hevc=1',
      )
      // A resposta fica guardada: uma detecção por sessão.
      canPlayType.mockReturnValue('')
      expect(canPlayHevc()).toBe(true)

      // Fora da Apple o hls.js precisa do MediaSource com HEVC.
      userAgent.mockReturnValue('Mozilla/5.0 (X11; Linux x86_64) Chrome/140')
      canPlayType.mockReturnValue('probably')
      resetHevcSupport()
      expect(canPlayHevc()).toBe(false)
      vi.stubGlobal('MediaSource', { isTypeSupported: () => true })
      resetHevcSupport()
      expect(canPlayHevc()).toBe(true)

      canPlayType.mockReturnValue('maybe')
      resetHevcSupport()
      expect(hlsTranscodeProxyUrl('http://x.test/live.ts')).toBe(
        '/stream-transcode?url=http%3A%2F%2Fx.test%2Flive.ts',
      )
    } finally {
      vi.unstubAllGlobals()
      canPlayType.mockRestore()
      userAgent.mockRestore()
      resetHevcSupport()
    }
  })

  it('backendHost: padrão do Electron ou host da própria página no navegador', () => {
    window.electron = {} as Window['electron']
    expect(backendHost()).toBe('127.0.0.1:8472')
    window.electron = { backendUrl: 'http://127.0.0.1:18472' } as Window['electron']
    expect(backendHost()).toBe('127.0.0.1:18472')
    expect(serverStreamUrl('/api/addons/torrent/a/f.mp4')).toBe('http://127.0.0.1:18472/api/addons/torrent/a/f.mp4')

    window.electron = undefined
    expect(backendHost()).toBe(window.location.host)
  })

  // ── Cobertura de endpoints ainda não testados ──────────────────────────

  it('fetchCategories envia GET para /api/categories', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, categories: [] }))
    await fetchCategories()
    expect(fetchMock).toHaveBeenCalledWith('/api/categories?playlists=functional', { headers: {}, credentials: 'include' })
  })

  it('fetchChannelGroups monta querystring e GET para /api/channel-groups', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, groups: [] }))
    await fetchChannelGroups({ category: 'news', limit: 10 })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/channel-groups?category=news&limit=10&compact=1&playlists=functional',
      { headers: {}, credentials: 'include' },
    )
  })

  it('fetchChannelGroups reconstrói primary e logos do formato compacto', async () => {
    const first = { id: 'a', title: 'A', url: 'u', logo: 'l', logo_candidates: ['l', 'm'], label: 'SD' }
    const explicit = { ...first, id: 'z' }
    fetchMock.mockResolvedValue(okJson({
      ok: true,
      groups: [
        { key: 'g', variants: [first, { ...first, id: 'b', logo_candidates: undefined }] },
        { key: 'h', primary: explicit, variants: [first], logo_candidates: ['x'] },
        { key: 'vazio', variants: [] },
      ],
    }))
    const response = await fetchChannelGroups({ category: 'news' })
    expect(response.groups[0].primary.id).toBe('a')
    expect(response.groups[0].logo_candidates).toEqual(['l', 'm'])
    expect(response.groups[1].primary.id).toBe('z')
    expect(response.groups[1].logo_candidates).toEqual(['x'])
    expect(response.groups[2].primary).toBeUndefined()
  })

  it('fetchChannels sem opts não produz querystring', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, channels: [] }))
    await fetchChannels()
    expect(fetchMock).toHaveBeenCalledWith('/api/channels', { headers: {}, credentials: 'include' })
  })

  it('fetchValidationPresets GET /api/presets', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, presets: {} }))
    await fetchValidationPresets()
    expect(fetchMock).toHaveBeenCalledWith('/api/presets', { headers: {}, credentials: 'include' })
  })

  it('fetchRunInsights com AbortSignal', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, run_id: 'abc' }))
    const ctrl = new AbortController()
    await fetchRunInsights(ctrl.signal)
    expect(fetchMock).toHaveBeenCalledWith('/api/run-insights', { headers: {}, credentials: 'include', signal: ctrl.signal })
  })

  it('fetchPlaylistStatus GET /api/playlist-status', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, functional_exists: true }))
    await fetchPlaylistStatus()
    expect(fetchMock).toHaveBeenCalledWith('/api/playlist-status', { headers: {}, credentials: 'include' })
  })

  it('fetchRemoteStatus GET /api/remote-status', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, status: 'idle' }))
    await fetchRemoteStatus()
    expect(fetchMock).toHaveBeenCalledWith('/api/remote-status', { headers: {}, credentials: 'include' })
  })

  it('fetchValidateStatus GET /api/validate/status', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, running: false, log: [] }))
    await fetchValidateStatus()
    expect(fetchMock).toHaveBeenCalledWith('/api/validate/status', { headers: {}, credentials: 'include' })
  })

  it('fetchStats GET /api/stats', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, generated: false, stats: {} }))
    await fetchStats()
    expect(fetchMock).toHaveBeenCalledWith('/api/stats', { headers: {}, credentials: 'include' })
  })

  it('startValidate posta preset', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, job_id: 'j1' }))
    await startValidate('full')
    expect(fetchMock).toHaveBeenCalledWith('/api/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ preset: 'full' }),
    })
  })

  it('cancelJob posta job_id', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true }))
    await cancelJob('job-123')
    expect(fetchMock).toHaveBeenCalledWith('/api/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ job_id: 'job-123' }),
    })
  })

  it('apiStop posta sem body', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true }))
    await apiStop()
    expect(fetchMock).toHaveBeenCalledWith('/api/stop', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: undefined,
    })
  })

  // ── Pipeline endpoints ──────────────────────────────────────────────────

  it('pipeline steps: apiUpdate, apiFetch, apiMerge, apiNormalize, apiProfiles, apiArchive, apiDashboard, apiValidateVod', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, job_id: 'j' }))
    await apiUpdate()
    await apiFetch()
    await apiMerge()
    await apiNormalize()
    await apiProfiles()
    await apiArchive()
    await apiDashboard()
    await apiValidateVod()
    expect(fetchMock).toHaveBeenCalledTimes(8)
    const endpoints = fetchMock.mock.calls.map((c) => c[0])
    expect(endpoints).toEqual([
      '/api/update', '/api/fetch', '/api/merge',
      '/api/normalize', '/api/profiles', '/api/archive', '/api/dashboard',
      '/api/validate-vod',
    ])
  })

  // ── Kodi endpoints ──────────────────────────────────────────────────────

  it('apiKodiSetup posta opts do Kodi', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true, kodi: {} }))
    await apiKodiSetup({ remote: true, playlist_url: 'http://x/m.m3u' })
    expect(fetchMock).toHaveBeenCalledWith('/api/kodi/setup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ remote: true, playlist_url: 'http://x/m.m3u' }),
    })
  })

  it('apiKodiInstallAddon posta corpo vazio (origem vem do servidor)', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true }))
    await apiKodiInstallAddon()
    expect(fetchMock).toHaveBeenCalledWith('/api/kodi/install-addon', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({}),
    })
  })

  it('apiKodiInstallInputstreams posta corpo vazio (origem vem do servidor)', async () => {
    fetchMock.mockResolvedValue(okJson({ ok: true }))
    await apiKodiInstallInputstreams()
    expect(fetchMock).toHaveBeenCalledWith('/api/kodi/install-inputstreams', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({}),
    })
  })

  // ── Probe ───────────────────────────────────────────────────────────────

  it('apiProbe retorna resultado JSON', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({ ok: true, playable: true }),
    })
    const result = await apiProbe('http://x/live.m3u8')
    expect(result).toMatchObject({ ok: true, playable: true })
  })

  it('apiProbe lida com JSON inválido retornando erro', async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 500,
      json: vi.fn().mockRejectedValue(new Error('parse error')),
    })
    const result = await apiProbe('http://x/live.m3u8')
    expect(result.ok).toBe(false)
    expect(result.error).toContain('HTTP 500')
  })

  // ── Error handling ──────────────────────────────────────────────────────

  it('erro HTTP com mensagem do backend no campo error', async () => {
    fetchMock.mockResolvedValue(errJson({ error: 'Pipeline em execução' }, 409))
    await expect(fetchStats()).rejects.toThrow('Pipeline em execução')
  })

  it('erro HTTP com mensagem do backend no campo message', async () => {
    fetchMock.mockResolvedValue(errJson({ message: 'Token inválido' }, 401))
    await expect(fetchKodiStatus()).rejects.toThrow('Token inválido')
  })

  it('erro HTTP sem mensagem no body usa só status', async () => {
    fetchMock.mockResolvedValue(errJson({}, 500))
    await expect(fetchKodiStatus()).rejects.toThrow('HTTP 500')
  })

  it('JSON inválido no sucesso lança erro de parse', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockRejectedValue(new Error('parse error')),
    })
    await expect(fetchKodiStatus()).rejects.toThrow('Resposta JSON inválida')
  })

  // ── Proxy URLs em modo Electron ─────────────────────────────────────────

  it('hlsTsProxyUrl no Electron usa iptv://', () => {
    window.electron = {} as Window['electron']
    expect(hlsTsProxyUrl('http://x.test/live.m3u8')).toBe(
      'iptv://stream?mode=hls-ts&url=http%3A%2F%2Fx.test%2Flive.m3u8',
    )
  })

  it('hlsTranscodeProxyUrl no Electron usa iptv://', () => {
    window.electron = {} as Window['electron']
    expect(hlsTranscodeProxyUrl('http://x.test/live.m3u8')).toBe(
      'iptv://stream?mode=hls-transcode&url=http%3A%2F%2Fx.test%2Flive.m3u8',
    )
  })
})

describe('sendPlaybackEvents (AUD-19)', () => {
  it('posta o lote com o token e devolve o status', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}', { status: 202 }))
    window.electron = { controlToken: 'secret-token' } as Window['electron']
    const events = [{ id: 'h1', kind: 'live', outcome: 'started' }]

    expect(await sendPlaybackEvents(events, true)).toBe(202)
    expect(fetchSpy).toHaveBeenCalledWith('http://127.0.0.1:8472/api/playback-events', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-IPTV-Control-Token': 'secret-token' },
      credentials: 'include',
      body: JSON.stringify({ events }),
      keepalive: true,
    })
    fetchSpy.mockRestore()
  })

  it('sem resposta devolve 0', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('offline'))
    expect(await sendPlaybackEvents([])).toBe(0)
    fetchSpy.mockRestore()
  })
})
