import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import * as api from './client'
import { missText, retrySearch } from '@/lib/addonMisses'

// Intercepte só o transporte. A expansão dos grupos compactos e a verificação
// da versão do backend continuam passando pelo mesmo cliente usado pela tela.
beforeEach(() => {
  vi.stubGlobal('fetch', async (input: string, init: RequestInit) => {
    const route = new URL(input, 'https://hub.invalid').pathname.slice('/api/'.length)
    const write = init.method === 'POST' && ({ secrets: 'secrets-revoke', 'runtime-settings': 'runtime-settings-save' } as Record<string, string>)[route]
    // GET /api/secrets devolve uma lista de itens iguais ao da revogação.
    const list = route === 'secrets' && !write
    const name = write || (list ? 'secrets-revoke' : route)
      .replace(/^vod\/series\/[^/]+\/episodes$/, 'vod-series-episodes')
      .replace(/^addons\/(catalog|meta|streams|subtitles)\/.+$/, 'addons-$1')
      .replaceAll('/', '-')
    const file = resolve(__dirname, '../../../../../../tests/fixtures/contracts', name + '.json')
    let text = readFileSync(file, 'utf8')
    if (list) text = JSON.stringify({ ok: true, secrets: [JSON.parse(text).secret] })
    if (route === 'playback-events') expect(init.method).toBe('POST')
    return new Response(text, { headers: { 'Content-Type': 'application/json' } })
  })
})

afterEach(() => vi.unstubAllGlobals())

it('reencontra o mesmo canal na busca, nos favoritos e no guia compacto', async () => {
  expect((await api.fetchCategories()).categories).toContainEqual(
    expect.objectContaining({ slug: 'noticias', count: 1 }),
  )
  const [group] = (await api.fetchChannelGroups({ category: 'noticias', q: 'Jornal' })).groups
  expect(group.primary.id).toBe('news')
  expect((await api.lookupChannelGroups(['NEWS'])).NEWS.primary.url).toBe(group.primary.url)
  expect((await api.fetchPreferences()).preferences.favorites).toMatchObject([{ key: 'NEWS', channel: { id: 'news' } }])
  const [live] = (await api.fetchGuideNow()).sections[0].live
  expect(live.group.primary.tvg_id).toBe('news.br')
  expect(live.now?.title).toBe('Jornal')
  expect((await api.fetchGuide(['news.br'])).guide['news.br'].now).toEqual(live.now)
})

it('resolve a fonte do episódio pelo id publicado', async () => {
  expect((await api.fetchVodMovies()).items[0].title).toBe('Lua')
  expect((await api.fetchVodRecordings()).items[0].title).toBe('Jornal')
  const [series] = (await api.fetchVodSeries()).items
  expect(series.title).toBe('Minha Série')
  const episodes = await api.fetchVodEpisodes(series.id)
  expect(episodes.series?.id).toBe(series.id)
  const [episode] = episodes.items
  expect(episode.episode).toBe(1)
  expect(episode.episode_title).toBe('A Chegada')
  expect(episodes.series?.meta?.poster_path).toBe('/capa-da-serie.jpg')
  const [source] = (await api.fetchVodSources(episode.id)).items
  expect(source.url).toBe('https://vod.example/series/show/S01E01.mp4')
  expect(episode.sources?.[0].url).toBe(source.url)
})

it('liga catálogo, busca, ficha, reprodução e legenda do addon', async () => {
  const [row] = (await api.fetchAddonCatalogs()).catalogs
  expect(row.addon).toBe('org.invalid.cinema')
  const [item] = (await api.fetchAddonCatalog(row)).items
  expect(item.name).toBe('Lua')
  expect((await api.searchAddons('Lua')).rows[0].items[0].id).toBe(item.id)
  expect((await api.fetchAddonMeta(item.type, item.id)).meta?.name).toBe(item.name)
  expect((await api.fetchAddonStreams(item.type, item.id)).streams[0].url).toBe('https://video.invalid/lua.mp4')
  expect((await api.fetchAddonSubtitles(item.type, item.id)).subtitles[0].lang).toBe('pt')
  expect(await api.sendPlaybackEvents([])).toBe(200)
})

it('conta debrid: lista, testa e resolve o torrent sem expor a chave', async () => {
  const { services } = await api.fetchDebridServices()
  const torbox = services.find(service => service.defined)
  expect(torbox).toEqual({ id: 'torbox', name: 'TorBox', secret: 'TORBOX_API_KEY', defined: true, cache_check: true, usenet: true })
  expect(await api.testDebridKey('torbox')).toMatchObject({ name: 'TorBox', expires_at: expect.any(Number) })
  const contract = JSON.parse(readFileSync(resolve(__dirname, '../../../../../../tests/fixtures/contracts/addons-streams-debrid.json'), 'utf8'))
  const [stream] = contract.streams as api.AddonStream[]
  expect(stream).toMatchObject({ playable: false, debrid: { name: 'TorBox', cached: true } })
  const link = await api.resolveDebrid({ info_hash: stream.info_hash!, file_idx: stream.file_idx!, filename: '', name: 'TorBox' }, new AbortController().signal)
  expect(link.url).toMatch(/^https:/)
})

it('NZB e AceStream: chegam sem endereço e tocam pelo pedido ao servidor', async () => {
  const engine = await api.fetchAcestreamEngine()
  expect(engine).toMatchObject({ defined: true, secret: 'ACESTREAM_ENGINE_URL', notice: expect.stringContaining('IP') })
  expect((await api.testAcestreamEngine()).version).toBe('3.2.3')
  const contract = JSON.parse(readFileSync(resolve(__dirname, '../../../../../../tests/fixtures/contracts/addons-streams-resolver.json'), 'utf8'))
  const streams = contract.streams as api.AddonStream[]
  expect(streams.map(stream => [stream.kind, stream.playable, stream.url, stream.resolver?.cached])).toEqual([
    ['nzb', false, undefined, true],
    ['acestream', false, undefined, null],
  ])
  expect(streams[0].nzb_id).toBeTruthy()
  expect(streams[1].ace_id).toHaveLength(40)
  for (const name of ['addons-resolve-nzb', 'addons-resolve-acestream']) {
    const found = JSON.parse(readFileSync(resolve(__dirname, '../../../../../../tests/fixtures/contracts', name + '.json'), 'utf8'))
    expect(found).toMatchObject({ ok: true, url: expect.any(String), name: expect.any(String) })
  }
})

it('adiciona o portal Stalker, que entra desabilitado', async () => {
  const input = { kind: 'stalker', name: 'Meu portal', portal: 'http://portal.invalid/c/', mac: '00:1A:79:AB:CD:EF' } as const
  expect((await api.createAddonList(input)).addon).toMatchObject({ name: 'Meu portal', enabled: false })
})

it('lê o addon que não respondeu e monta a nova tentativa só do que faltou', async () => {
  const contract = (name: string) => JSON.parse(readFileSync(resolve(__dirname, '../../../../../../tests/fixtures/contracts', name + '.json'), 'utf8'))
  const late = contract('addons-search-late').unanswered as api.AddonMiss[]
  expect(missText(late)).toBe('Cinema Lento: demorou a responder')
  expect(missText(contract('addons-catalog-late').unanswered)).toBe('Cinema Lento: demorou a responder')
  expect(missText(contract('addons-catalogs-paused').unanswered)).toBe('Cinema Lento: em pausa após falhas seguidas')
  const again = await retrySearch(late, 'Lua')
  expect(again.misses).toEqual([])
  expect(again.rows).toMatchObject([{ addon: 'org.invalid.lento', addon_name: 'Cinema Lento', id: 'filmes', section: 'movie', items: [{ name: 'Lua' }] }])
})

it('envia o addon à TV pelo código e acompanha pelo recibo', async () => {
  const sent = await api.sendAddonToTv('KTR4X9', 'https://cinema.invalid/manifest.json')
  if (!sent.ok) throw new Error(sent.error)
  expect(sent).toMatchObject({ status: 'received', poll_seconds: 3, addon: { name: 'Cinema' } })
  expect(sent.receipt).toEqual(expect.any(String))
  expect(await api.fetchAddonPairStatus(sent.receipt)).toMatchObject({ status: 'waiting', addon: null, error: '' })
})

it('reconhece o backend, o job e os ajustes sem expor valores de segredo', async () => {
  expect((await api.fetchBackendState()).capabilities).toContain('scoped_job_control')
  const job = await api.startValidate()
  expect(job.job_id).toBe('job-1')
  expect((await api.fetchValidateStatus()).job_id).toBe(job.job_id)
  expect((await api.getRuntimeSettings()).settings[0].key).toEqual(expect.any(String))
  expect((await api.saveRuntimeSettings({ IPTV_LOGO_SCAN: '1' })).env?.IPTV_LOGO_SCAN).toBe('1')
  expect(await api.changeSecret({ action: 'revoke', key: 'TMDB_API_TOKEN' })).toMatchObject({
    ok: true, secret: { defined: false, key: 'TMDB_API_TOKEN' },
  })
  const secrets = await api.getSecrets()
  expect(secrets.length).toBeGreaterThan(0)
  for (const secret of secrets) {
    expect(secret.defined).toBe(false)
    expect(secret).not.toHaveProperty('value')
  }
})

it('conecta um servidor remoto, toca pelo proxy e devolve o progresso', async () => {
  const form = { kind: 'jellyfin', name: 'Casa', url: 'http://jf.invalid', username: 'Ana', password: 'x' } as const
  expect((await api.testRemoteServer(form)).server.libraries).toContain('Filmes')
  const added = (await api.addRemoteServer(form)).addon
  expect(added).toMatchObject({ name: 'Casa', enabled: true })
  expect((await api.loginRemoteServer(added?.id ?? '', { username: 'Ana', password: 'x' })).ok).toBe(true)
  const contract = (name: string) => JSON.parse(readFileSync(resolve(__dirname, '../../../../../../tests/fixtures/contracts', name + '.json'), 'utf8'))
  const [stream] = contract('addons-streams-remote').streams as api.AddonStream[]
  expect(stream.playable && api.isServerStream(stream.url ?? '')).toBe(true)
  // O Hub declara `remote=1` (rotas conferidas em client.routes.test.ts); quem não declara recebe o motivo.
  const [older] = contract('addons-streams-remote-older').streams as api.AddonStream[]
  expect(older).toMatchObject({ playable: false, reason: expect.stringContaining('atualize o aplicativo') })
  expect(older.url).toBeUndefined()
  const [item] = contract('addons-catalog-remote').items as api.AddonItem[]
  expect(api.listImage(item.poster)).toBe(item.poster)
  expect(api.serverStreamUrl(stream.url)).toBe(window.location.origin + stream.url)
  expect(await api.reportRemoteProgress({ stream: stream.url ?? '', event: 'pause', position: 1, duration: 2 }, true)).toBe(true)
  const servers = contract('addons-with-servers').servers as Record<string, api.RemoteServerInfo>
  expect(servers[added?.id ?? '']).toMatchObject({ kind: 'jellyfin', credential: true, progress: true })
  const login = await api.startPlexLogin()
  expect(login.link).toBe('https://plex.tv/link')
  expect((await api.fetchPlexLogin(login.flow)).servers).toMatchObject([{ name: 'Casa', owned: true }])
  await api.cancelPlexLogin(login.flow)
})

it('o progresso que não chega não derruba a reprodução', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('rede')))
  expect(await api.reportRemoteProgress({ stream: '/x', event: 'stop', position: 1, duration: 2 })).toBe(false)
})
