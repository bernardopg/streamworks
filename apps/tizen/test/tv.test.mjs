import { after, before, test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash, randomBytes } from 'node:crypto'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { gzipSync } from 'node:zlib'
import { createServer } from 'node:net'
import { spawn } from 'node:child_process'
import { chromium } from '../../hub/node_modules/playwright/index.mjs'
import { startRealBackend, publishMovie } from '../../hub/e2e/realBackend.ts'

const repo = resolve(import.meta.dirname, '../../..')
const output = join(repo, 'build/tizen')
const token = randomBytes(18).toString('hex')
let backend, browser
before(async () => {
  browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] })
  backend = await startRealBackend({
    snapshots: ['tv'], currentRunId: 'tv',
    env: () => ({ IPTV_CATALOG_AUTH_MODE: 'required', IPTV_CATALOG_READ_TOKENS: token })
  })
  assert.ok(backend.mediaAvailable)
  publishMovie(backend)
  const folder = join(backend.root, 'playlists/snapshots/tv/derived/catalog-v3')
  mkdirSync(folder, { recursive: true })
  const source = { country: 'BR', format: 'HLS', health: 'ok', url: backend.originUrl + '/live/index.m3u8' }
  const cards = Array.from({length: 22}, (_, i) => ({
    name: i ? 'Esporte ' + String(i).padStart(2, '0') : 'Ação 24',
    key: 'tv-' + i, genre: 'sport', variants: [{...source, url: source.url + '?canal=' + i}]
  }))
  cards[0].variants = [source, { ...source, country: 'US', url: backend.originUrl + '/news/index.m3u8' }]
  cards.push({name: 'Oculto', adult: true, variants: [source]})
  const bytes = JSON.stringify({bucket: 0, cards})
  const sha256 = createHash('sha256').update(bytes).digest('hex')
  writeFileSync(join(folder, sha256 + '.json.gz'), gzipSync(bytes))
  writeFileSync(join(folder, 'manifest.json'), JSON.stringify({
    contract: 'streamworks_catalog_v3', working: ['ok', 'instavel'],
    tabs: [{slug: 'sport', title: 'Esportes'}], parts: [{bucket: 0, cards: cards.length, sha256}]
  }))
})
after(async () => { await browser?.close(); await backend?.close() })

async function launch(t, brew = false, mock = false) {
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 },
    ...(process.env.TV_RECORD ? { recordVideo: { dir: output, size: {width: 1280, height: 720} } } : {}) })
  page.setDefaultTimeout(10000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  t.after(async () => { await page.context().close(); assert.deepEqual(errors, []) })
  if (mock) await page.addInitScript(() => {
    const api = window.fixture = { events: [], keys: [], handles: 0, max: 0 }
    window.tizen = { tvinputdevice: { getKey: () => null, registerKey: k => api.keys.push(k) },
      application: { getCurrentApplication: () => ({ exit: () => api.exited = true }) } }
    window.webapis = { avplay: {
      open(url) {
        api.events.push(new URL(url).pathname)
        api.max = Math.max(api.max, ++api.handles)
      },
      close() { --api.handles }, stop() {}, setDisplayRect() {}, setDisplayMethod() {},
      setListener(listener) { api.listener = listener },
      prepareAsync(ok, fail) {
        if (!api.stale) { api.stale = ok; fail() } else ok()
      },
      play() { api.plays = (api.plays || 0) + 1; api.listener.oncurrentplaytime(1800) },
      pause() { api.paused = true }, getDuration() { return 60000 },
      seekTo(ms) { api.seek = ms }, setStreamingProperty(k, v) { api.header = [k, v] },
      getTotalTrackInfo: () => [{type: 'AUDIO', index: 3}, {type: 'TEXT', index: 7}],
      getCurrentStreamInfo: () => [], setSilentSubtitle() {},
      setSelectTrack(type, i) { api.track = [type, i] }
    }}
  })
  if (brew) {
    const manifest = JSON.parse(readFileSync(join(output, 'module/package.json')))
    assert.equal(manifest.packageType, 'app')
    const base = 'http://127.0.0.1:8081/module/npm%2Ftest/'
    await page.context().grantPermissions(['local-network-access'], { origin: new URL(base).origin })
    await page.route(base + '**', route => {
      const file = route.request().url().slice(base.length)
      if (!/^web\/[a-z0-9.-]+$/.test(file)) return route.fulfill({status: 404})
      return route.fulfill({path: join(output, 'module', file)})
    })
    await page.goto(base + manifest.appPath)
  } else await page.goto(pathToFileURL(join(output, 'widget/web/index.html')).href)
  return page
}
async function press(page, ...keys) {
  for (const key of keys) {
    if (typeof key === 'number') await page.evaluate(keyCode =>
      document.dispatchEvent(new KeyboardEvent('keydown', {keyCode})), key)
    else await page.keyboard.press(key)
  }
}
async function login(page, base = backend.baseUrl) {
  await page.locator('input[type=url]').fill(base)
  await page.locator('input[type=password]').fill(token)
  await press(page, 'ArrowDown', 'Enter')
  await page.getByText('23 canais', {exact:true}).waitFor()
  assert.ok(!JSON.stringify(await page.evaluate(() => ({...localStorage}))).includes(token))
}
test('Módulo · autenticação, categorias, favoritos, busca e Back', async t => {
  const page = await launch(t, true)
  await page.screenshot({ path: join(output, 'connect.png') })
  await page.locator('input[type=url]').fill(backend.baseUrl)
  await press(page, 'ArrowDown', 'ArrowDown', 'Enter')
  await page.getByText(/Acesso recusado/).waitFor()
  await login(page)
  await page.screenshot({path: join(output, 'home.png')})
  assert.deepEqual(await page.locator('.tile small').allTextContents().then(a => a.slice(0, 2)), ['BR · Esportes', 'US · Esportes'])
  await press(page, 'ArrowRight', 'Enter', 'Enter')
  await page.getByRole('heading', { name: 'Esportes' }).waitFor()
  await press(page, 'ArrowDown', 'ArrowDown', 'Enter')
  assert.match(await page.locator(':focus').innerText(), /Esporte 07/)
  await press(page, 'Enter', 'ArrowRight', 'Enter', 10009)
  assert.match(await page.locator(':focus').innerText(), /Esporte 07/)
  await press(page, 10009, 10009)
  await page.getByText('Seus favoritos').waitFor()
  await press(page, '2', '4', 'ArrowDown', 'Enter')
  assert.equal(await page.locator('.tile').count(), 2)
  await press(page, 10009)
  await page.locator('input').fill('acao')
  await press(page, 'ArrowDown', 'Enter')
  assert.equal(await page.locator('.tile').count(), 2)
})
test('Widget · AVPlay simulado, falha, callback antigo, 20 trocas e saída', async t => {
  const page = await launch(t, false, true)
  await login(page)
  // Alguns firmwares só informam keyCode, sem KeyboardEvent.key.
  await press(page, 39, 13, 13, 13, 13)
  const state = () => page.evaluate(() => fixture)
  assert.deepEqual((await state()).events, ['/live/index.m3u8', '/hls-proxy'])
  await page.evaluate(() => fixture.stale())
  assert.equal((await state()).plays, 1)
  assert.equal((await state()).keys.length, 8)
  await press(page, 'ArrowUp')
  assert.deepEqual((await state()).track, ['AUDIO', 3])
  await press(page, 'ArrowDown')
  assert.deepEqual((await state()).track, ['TEXT', 7])
  await press(page, 19, 415)
  assert.ok((await state()).paused)
  for (let i = 0; i < 20; i++) await press(page, 427)
  assert.equal((await state()).plays, 22)
  assert.equal((await state()).max, 1)
  await press(page, 413, 10009, 10009, 10009, 10009)
  assert.equal((await state()).handles, 0)
  assert.ok((await state()).exited)
})
test('Control Room · MP4 decodificado, pausa, retomada e Voltar', async t => {
  const page = await launch(t)
  await login(page)
  await press(page, 'ArrowRight', 'ArrowRight', 'Enter')
  await page.locator('.tile').first().waitFor()
  await press(page, 'Enter', 'Enter')
  await page.waitForFunction(() => video.videoWidth > 0 && video.currentTime > 1.2)
  await press(page, 19)
  assert.ok(await page.evaluate(() => video.paused))
  await press(page, 10009)
  await page.getByText(/Retomar em/).waitFor()
  await press(page, 'Enter')
  await page.waitForFunction(() => video.currentTime > 1 && video.videoWidth > 0)
  await press(page, 10009, 10009)
  assert.match(await page.locator(':focus').innerText(), /Filme Clássico/)
})
test('Control Room · HLS pelo relay com segmentos reais', async t => {
  const page = await launch(t, true)
  // Só a origem direta do navegador cai. O relay do Control Room segue acessível.
  await page.route(backend.originUrl + '/live/**', route => route.fulfill({ status: 403 }))
  await login(page)
  await press(page, 'Enter', 'Enter', 'Enter')
  await page.waitForFunction(() => video.videoWidth > 0 && video.currentTime > 0.4)
  assert.ok(backend.originRequests().some(s => s.includes('seg00.ts')))
  assert.ok(await page.evaluate(() => player.state().history.some(e => e.relay && e.event === 'progresso')))
  await press(page, 10009)
  assert.equal(await page.locator(':focus').innerText(), 'Assistir')
})

test('Gateway Caddy · preflight, token obrigatório e VOD no módulo', { skip: !process.env.TV_CADDY }, async t => {
  const socket = createServer()
  await new Promise(done => socket.listen(0, '127.0.0.1', done))
  const base = 'http://127.0.0.1:' + socket.address().port
  await new Promise(done => socket.close(done))
  const config = readFileSync(join(repo, 'deploy/docker/Caddyfile'), 'utf8')
    .replace(':8080 {', base + ' {').replaceAll('control-room:8472', backend.baseUrl)
  const path = join(backend.root, 'Caddyfile')
  writeFileSync(path, config)
  const child = spawn(process.env.TV_CADDY, ['run', '--config', path], {
    cwd: backend.root, env: { HOME: backend.root, PLAYLIST_TOKEN: 'fixture' }, stdio: 'ignore'
  })
  t.after(() => { child.kill() })
  for (let i = 0; i < 100; i++) {
    if (await fetch(base + '/healthz').then(r => r.ok, () => false)) break
    await new Promise(done => setTimeout(done, 30))
  }
  const url = base + '/catalog/api/vod/movies'
  const response = await fetch(url, {headers: { Origin: 'null' }})
  assert.equal(response.status, 401)
  assert.equal(response.headers.get('access-control-allow-origin'), 'null')
  assert.equal(response.headers.get('set-cookie'), null)
  assert.equal(response.headers.get('access-control-allow-credentials'), null)
  for (const [method, origin] of [['POST', 'null'], ['OPTIONS', 'https://other.invalid']]) {
    const denied = await fetch(url, { method, headers: {Origin: origin} })
    assert.equal(denied.status, 404)
  }
  const page = await launch(t, true)
  await login(page, base + '/catalog')
  await press(page, 'ArrowRight', 'ArrowRight', 'Enter')
  await page.getByText('Filme Clássico').waitFor()
})

test('Série · temporada, seek, suspensão e retomada no AVPlay simulado', async t => {
  const page = await launch(t, true, true)
  await login(page)
  await page.route(backend.baseUrl + '/api/vod/series**', route => {
    const url = new URL(route.request().url())
    const season = Number(url.searchParams.get('season') || 1)
    const episode = { id: 'e' + season, title: 'Temporada de teste ' + season, episode: 1,
      headers: { 'User-Agent': 'TV-Teste' }, url: backend.originUrl + '/movie/clip.mp4' }
    const json = url.pathname.endsWith('/episodes')
      ? { seasons: [{season: 1}, {season: 2}], season, items: [episode] }
      : { total: 1, items: [{id: 'serie', title: 'Teste de série'}] }
    return route.fulfill({json})
  })
  await press(page, 'ArrowRight', 'ArrowRight', 'ArrowRight', 'Enter')
  await page.getByText('Teste de série', {exact:true}).waitFor()
  await press(page, 'Enter')
  await page.getByText('Temporada 1', {exact:true}).waitFor()
  await press(page, 'ArrowDown', 'Enter')
  await page.getByText('Temporada 2', {exact:true}).waitFor()
  await press(page, 'Enter', 'Enter', 'ArrowRight')
  assert.equal(await page.evaluate(() => fixture.seek), 11800)
  assert.deepEqual(await page.evaluate(() => fixture.header), ['USER_AGENT', 'TV-Teste'])
  const visible = hidden => page.evaluate(value => {
    Object.defineProperty(document, 'hidden', {value, configurable: true})
    document.dispatchEvent(new Event('visibilitychange'))
  }, hidden)
  await visible(true)
  assert.equal(await page.evaluate(() => fixture.handles), 0)
  await visible(false)
  assert.equal(await page.evaluate(() => fixture.handles), 1)
  assert.equal(await page.evaluate(() => fixture.seek), 11800)
  await press(page, 10009, 10009)
  assert.match(await page.locator(':focus').innerText(), /Temporada de teste 2/)
})

test('Conexão · rejeita endereço com segredo, redirecionamento e manifesto malformado', async t => {
  const page = await launch(t, true)
  await page.locator('input[type=url]').fill(backend.baseUrl + '?senha=teste')
  await press(page, 'ArrowDown', 'ArrowDown', 'Enter')
  await page.getByText(/Use http/).waitFor()
  await page.route(backend.baseUrl + '/api/catalog-v3/manifest',
    route => route.fulfill({status: 302, headers: { Location: backend.originUrl + '/forbidden' }}))
  await page.locator('input[type=url]').fill(backend.baseUrl)
  await page.locator('input[type=password]').fill(token)
  await press(page, 'ArrowDown', 'Enter')
  await page.getByText(/Sem resposta/).waitFor()
  assert.ok(!backend.originRequests().some(r => r.includes('/forbidden')))
  await page.route(backend.baseUrl + '/api/catalog-v3/manifest', route => route.fulfill({json: {}}))
  await press(page, 'Enter')
  await page.getByText(/catálogo v3 válido/).waitFor()
  assert.equal(await page.evaluate(() => localStorage.length), 0)
})
