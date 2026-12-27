import { spawnSync } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { _electron, expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { startFallbackOrigin, type FallbackOrigin } from './fallbackOrigin'
import { publishMovie, startRealBackend, type RealBackend, type SyntheticChannel } from './realBackend'

// COV-12: cada desvio de docs/architecture/playback.md, do navegador até a
// origem, passando pelo control_room_server.py real. O teste confere o caminho
// usado e a imagem andando com som: trocar de caminho sem mostrar vídeo não
// serve. Queda de canal no ar está em liveRecovery.spec.ts.
const hasFfmpeg = spawnSync('ffmpeg', ['-version'], { stdio: 'ignore' }).status === 0

let web: FallbackOrigin
let secure: FallbackOrigin
let backend: RealBackend
let channels: SyntheticChannel[]

test.skip(!hasFfmpeg, 'sem ffmpeg para gerar a mídia')
// O certificado da origem HTTPS é gerado na hora.
test.use({ ignoreHTTPSErrors: true })

test.beforeAll(async () => {
  test.setTimeout(120_000)
  web = await startFallbackOrigin()
  secure = await startFallbackOrigin({ tls: true })
  channels = Object.entries({
    'Painel Bom': `${web.url}/live/painel/senha/11.ts`,
    'Painel Quebrado': `${web.url}/live/quebrado/senha/12.ts`,
    'Lista Fechada': `${secure.url}/fechada/h264/index.m3u8`,
    'Fluxo Fechado': `${secure.url}/fluxo/h264/live.ts`,
    'Arquivo Fechado': `${secure.url}/arquivo/h264/filme.mp4`,
    'Lista Antiga': `${web.url}/lista/mpeg2/index.m3u8`,
    'Lista Muda': `${web.url}/muda/latm/index.m3u8`,
    'Fluxo Antigo': `${web.url}/antigo/mpeg2/live.ts`,
    'Manifesto Fechado': `${web.url}/dash/h264/dash/index.mpd`,
    'Conexão Curta': `${web.url}/curta/h264/live.ts`,
    'Lista Instável': `${web.url}/instavel/h264/index.m3u8`,
    'Fonte Lenta': `${web.url}/lenta/mpeg2/live.ts`,
    'Dupla Fonte': `${web.url}/morta/h264/index.m3u8`,
  }).map(([name, path], index) => ({ id: `desvio-${index}.br`, name, group: 'Esportes', path }))
  channels.push({ ...channels.at(-1)!, path: `${web.url}/viva/h264/index.m3u8` })
  backend = await startRealBackend({ channels, originCertificate: secure.certificate })
})

test.afterEach(async ({ browserName: _browserName }, info) => {
  if (info.status === info.expectedStatus) return
  const requests = [...web.requests('/'), ...secure.requests('/')]
  await info.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
  await info.attach('origem.txt', { body: requests.map(r => `${r.path}${r.browser ? ' (navegador)' : ''}`).join('\n'), contentType: 'text/plain' })
})

test.afterAll(async () => {
  await backend?.close()
  await web?.close()
  await secure?.close()
})

interface Call { path: string; url: string; status: number }

/** Abre o canal e devolve os pedidos de mídia que a página fez ao servidor. */
async function open(page: Page, name: string, server = backend): Promise<Call[]> {
  const calls: Call[] = []
  page.on('response', response => {
    const { pathname } = new URL(response.url())
    if (/^\/(hls-proxy|stream-transcode)$/.test(pathname)) calls.push({ path: pathname, url: response.url(), status: response.status() })
  })
  const sources = channels.filter(channel => channel.name === name)
  // O histórico abre a fonte sem depender de como o Hub classifica o canal.
  // Gravado com o Hub parado em outra página: ele regrava a biblioteca ao sair.
  await page.goto(`${server.baseUrl}/api/health`)
  await page.evaluate(item => {
    localStorage.setItem('iptv_library_v2', JSON.stringify({ updatedAt: Date.now(), favorites: [], vodProgress: {}, history: [item] }))
  }, { title: name, id: sources[0].id, group: 'Esportes', url: sources[0].path, source: 'qa', logo: '', quality: 'HD', tvg_id: sources[0].id })
  await page.goto(`${server.baseUrl}/app/#/live/${sources.length > 1 ? 'esportes' : '__history__'}`)
  await page.getByRole('button', { name: new RegExp(`Assistir ${name}`) }).first().click()
  return calls
}

const used = (calls: Call[], path: string) => calls.some(call => call.path === path)
const position = (page: Page) => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0)

async function plays(page: Page, engine: string, timeout = 30_000) {
  await expect.poll(() => page.evaluate(() => {
    const video = document.querySelector('video') as (HTMLVideoElement & { webkitAudioDecodedByteCount: number }) | null
    if (!video || video.currentTime < 1) return null
    return {
      engine: video.dataset.streamEngine,
      picture: video.videoWidth > 0 && video.getVideoPlaybackQuality().totalVideoFrames > 10,
      audio: video.webkitAudioDecodedByteCount > 0,
    }
  }), { timeout }).toEqual({ engine, picture: true, audio: true })
  await expect(page.getByText('Fonte indisponível')).toHaveCount(0)
}

/** Painel Xtream: o mesmo canal em `.ts` e em `.m3u8`. */
const panel = (prefix: string, segments: boolean) => web.rule(prefix, ({ path }, res) => {
  const name = path.split('/').at(-1)!
  if (/^\d+\.ts$/.test(name)) {
    const clip = web.file('h264/live.ts')
    res.writeHead(200, { 'Content-Type': 'video/mp2t', 'Content-Length': clip.length }).end(clip)
  } else if (name.endsWith('.m3u8')) {
    res.writeHead(200, { 'Content-Type': 'application/vnd.apple.mpegurl' }).end(web.file('h264/index.m3u8'))
  } else if (segments) res.writeHead(200, { 'Content-Type': 'video/mp2t' }).end(web.file(`h264/${name}`))
  else res.writeHead(404).end()
  return true
})

/** Painel que fecha a conexão a cada segmento; devolve quantas foram abertas. */
function shortConnections(): () => number {
  let opened = 0
  web.rule('/curta/', (_request, res) => {
    // Cada conexão entrega um segmento, corta o seguinte no meio de um pacote e
    // fecha, como o painel com o limite de conexões estourado.
    const next = opened++
    res.writeHead(200, { 'Content-Type': 'video/mp2t' })
    res.write(web.file(`h264/seg${next}.ts`))
    res.write(web.file(`h264/seg${next + 1}.ts`).subarray(0, 100))
    setTimeout(() => res.end(), 1_000)
    return true
  })
  return () => opened
}

test('MPEG-TS de painel abre pelo HLS da mesma origem', async ({ page }) => {
  panel('/live/painel/', true)
  await open(page, 'Painel Bom')
  await plays(page, 'hls')
})

test('HLS negociado sem segmentos volta ao MPEG-TS original', async ({ page }) => {
  panel('/live/quebrado/', false)
  const calls = await open(page, 'Painel Quebrado')
  await plays(page, 'mpegts')
  expect(web.requests('/live/quebrado/').some(({ path }) => path.endsWith('/12.m3u8')), 'tentou o HLS').toBe(true)
  expect(used(calls, '/stream-transcode')).toBe(false)
})

for (const [name, prefix, engine] of [
  ['Lista Fechada', '/fechada/', 'hls'],
  ['Fluxo Fechado', '/fluxo/', 'mpegts'],
] as const) {
  test(`${name}: origem HTTPS sem CORS passa ao proxy do servidor`, async ({ page }) => {
    const calls = await open(page, name)
    await plays(page, engine)
    expect(secure.requests(prefix).some(({ browser }) => browser), 'tentou direto').toBe(true)
    expect(used(calls, '/hls-proxy')).toBe(true)
    expect(used(calls, '/stream-transcode')).toBe(false)
  })
}

test('MP4 que a origem recusa ao navegador passa ao proxy', async ({ page }) => {
  secure.rule('/arquivo/', ({ browser }, res) => {
    if (browser) res.writeHead(403).end()
    return browser
  })
  const calls = await open(page, 'Arquivo Fechado')
  await plays(page, 'native')
  expect(secure.requests('/arquivo/').some(({ browser }) => browser), 'tentou direto').toBe(true)
  expect(used(calls, '/hls-proxy')).toBe(true)
})

// O hls.js pula sem erro a faixa que não conhece: o canal em MPEG-2 ficava só
// com o som, e o canal com áudio LATM ficava mudo.
for (const name of ['Lista Antiga', 'Lista Muda', 'Fluxo Antigo']) {
  test(`${name}: faixa que o navegador não decodifica é convertida`, async ({ page }) => {
    const calls = await open(page, name)
    await plays(page, 'hls-ffmpeg')
    expect(used(calls, '/stream-transcode')).toBe(true)
  })
}

test('DASH sem CORS é lido pelo servidor', async ({ page }) => {
  await open(page, 'Manifesto Fechado')
  await plays(page, 'hls-ffmpeg')
  expect(web.requests('/dash/').some(({ browser }) => browser), 'tentou direto').toBe(true)
})

test('painel que fecha a conexão é reaberto pelo relay sem o player notar', async ({ page }) => {
  const opened = shortConnections()
  const calls = await open(page, 'Conexão Curta')
  await plays(page, 'mpegts')
  await expect.poll(() => position(page), { timeout: 25_000 }).toBeGreaterThan(8)
  expect(opened()).toBeGreaterThan(3)
  expect(calls.filter(({ url }) => url.includes('live=1'))).toHaveLength(1)
})

test('conversão que passa do prazo é pedida de novo na mesma sessão', async ({ page }) => {
  test.setTimeout(90_000)
  let first = 0
  web.rule('/lenta/', (_request, res, raw) => {
    // Só o FFmpeg manda esse cabeçalho: a origem o deixa esperando.
    if (!raw.headers['icy-metadata']) return false
    first ||= Date.now()
    setTimeout(() => {
      if (!res.destroyed) res.writeHead(200, { 'Content-Type': 'video/mp2t' }).end(web.file('mpeg2/live.ts'))
    }, Math.max(0, first + 25_000 - Date.now()))
    return true
  })
  const calls = await open(page, 'Fonte Lenta')
  await plays(page, 'hls-ffmpeg', 70_000)
  const conversions = calls.filter(({ path }) => path === '/stream-transcode')
  expect(conversions.slice(0, 2).map(({ status }) => status)).toEqual([504, 200])
  expect(conversions[1].url).toBe(conversions[0].url)
})

test('conversão que falha troca de fonte', async ({ page }) => {
  web.rule('/morta/', ({ path }, res) => {
    if (path.endsWith('.m3u8')) return false
    res.writeHead(200, { 'Content-Type': 'video/mp2t' }).end('isto não é vídeo')
    return true
  })
  const calls = await open(page, 'Dupla Fonte')
  await plays(page, 'hls')
  expect(calls.find(({ path }) => path === '/stream-transcode')?.status).toBe(502)
  expect(web.requests('/viva/').some(({ path }) => path.includes('/seg'))).toBe(true)
})

test('filme cuja fonte morreu retoma na outra, no ponto em que estava', async ({ page }) => {
  test.setTimeout(90_000)
  const file = '/filme/h264/filme.mp4'
  publishMovie(backend, 'some.mp4', [web.url + file, secure.url + file])
  const slider = page.getByRole('slider', { name: 'Posição do vídeo' })
  const at = () => slider.getAttribute('aria-valuenow').then(Number)
  const watch = async (button: RegExp) => {
    await page.goto(`${backend.baseUrl}/app/#/cinema`)
    await page.getByRole('button', { name: /Filme Clássico/ }).first().click()
    await page.getByRole('dialog').getByRole('button', { name: button }).first().click()
  }
  await watch(/^Assistir/)
  await expect.poll(() => position(page), { timeout: 40_000 }).toBeGreaterThan(1)
  await page.mouse.move(400, 300)
  await slider.hover()
  const box = (await slider.boundingBox())!
  await slider.click({ position: { x: box.width / 2, y: box.height / 2 } })
  await expect.poll(at).toBeGreaterThan(5)
  await page.waitForTimeout(3_000)
  const stopped = await at()
  const used = secure.requests('/filme/').length ? secure : web
  const other = used === secure ? web : secure
  expect(other.requests('/filme/')).toHaveLength(0)
  used.rule('/filme/', (_request, res) => { res.writeHead(404).end(); return true })
  await page.mouse.move(400, 300)
  await page.getByLabel('Fechar player', { exact: true }).click()
  await expect(page.locator('video')).toHaveCount(0)
  // O Chromium guarda a mídia na memória da página, mesmo com `no-store`.
  await page.reload()
  await watch(/^(Continuar|Retomar|Assistir)/)
  await expect.poll(() => other.requests('/filme/').length, { timeout: 40_000 }).toBeGreaterThan(0)
  await expect.poll(at, { timeout: 40_000 }).toBeGreaterThan(stopped - 5)
})

// No desktop os desvios passam pelo `iptv://` do processo principal: relay de
// HLS para MPEG-TS, reabertura do ao vivo e conversão pelo FFmpeg local.
test('Electron: relay, reabertura e conversão no processo principal', async () => {
  test.setTimeout(150_000)
  const local = await startRealBackend({ channels, port: 8472 })
  const profile = await mkdtemp(join(tmpdir(), 'hub-desvios-'))
  const app = await _electron.launch({
    args: ['.', '--user-data-dir=' + profile, '--no-sandbox'],
    env: { ...process.env, STREAMWORKS_CLOSE_TO_TRAY: '0' },
  })
  try {
    const page = await app.firstWindow()
    await page.waitForURL(local.baseUrl + '/app/')
    const source = () => page.evaluate(() => document.querySelector('video')?.currentSrc ?? '')

    for (const name of ['Lista Antiga', 'Lista Muda', 'Fluxo Antigo']) {
      await open(page, name, local)
      await plays(page, 'native')
      expect(await source(), name).toContain('mode=hls-transcode')
    }

    const opened = shortConnections()
    await open(page, 'Conexão Curta', local)
    await plays(page, 'mpegts')
    await expect.poll(() => position(page), { timeout: 25_000 }).toBeGreaterThan(8)
    expect(opened()).toBeGreaterThan(3)

    // O hls.js pede o segmento aos 0, 1, 3 e 7 s e desiste aos 8 s, antes da
    // quinta tentativa: quem recebe o primeiro segmento bom é o relay.
    let refused = 0
    web.rule('/instavel/', ({ path }, res) => {
      if (!path.endsWith('.ts') || refused >= 4) return false
      refused++
      res.writeHead(503).end()
      return true
    })
    await open(page, 'Lista Instável', local)
    await plays(page, 'mpegts', 40_000)
  } finally {
    await app.close()
    await local.close()
    await rm(profile, { recursive: true, force: true })
  }
})
