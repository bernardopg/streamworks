import { spawnSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { _electron, expect, type ElectronApplication, type Page } from '@playwright/test'
import { test } from './coverage'
import { publishMovie, startRealBackend, type RealBackend } from './realBackend'

// COV-12: troca de faixa de áudio e de legenda contra o servidor real. Cada
// faixa é um tom diferente, e o teste mede o tom que sai do `<video>`: menu
// marcado não prova que o som mudou.
const DUBBED = 440
const ORIGINAL = 1760
const FILE = 'dual.mkv'

const movie = { id: 'tt7654321', type: 'movie', name: 'Mar Sintético' }
const srt = (text: string) => `1\n00:00:00,000 --> 00:01:00,000\n<i>${text}</i>\n`

function ffmpeg(...args: string[]) {
  const made = spawnSync('ffmpeg', ['-v', 'error', '-nostdin', '-y',
    '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25',
    '-f', 'lavfi', '-i', `sine=frequency=${DUBBED}:sample_rate=48000`,
    '-f', 'lavfi', '-i', `sine=frequency=${ORIGINAL}:sample_rate=48000`,
    '-t', '60', '-map', '0:v', '-map', '1:a', '-map', '2:a',
    '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-g', '25', ...args], { encoding: 'utf8' })
  expect(made.status, made.stderr).toBe(0)
}

async function start(port?: number): Promise<RealBackend> {
  const backend = await startRealBackend({
    port,
    channels: [
      { id: 'dual.br', name: 'Canal Dual', group: 'Esportes', path: '/dual/master.m3u8' },
      { id: 'filme.br', name: 'Filme Clássico', group: 'Filmes', path: `/movie/${FILE}` },
    ],
    addonFiles: origin => ({
      'addon/manifest.json': {
        id: 'org.invalid.legendas', version: '1.0.0', name: 'Cinema Legendado', description: 'Addon de teste',
        resources: ['catalog', 'meta', 'stream', 'subtitles'], types: ['movie'],
        catalogs: [{ id: 'filmes', type: 'movie', name: 'Fileira Legendada' }],
      },
      'addon/catalog/movie/filmes.json': { metas: [movie] },
      'addon/meta/movie/tt7654321.json': { meta: movie },
      'addon/stream/movie/tt7654321.json': { streams: [{ name: 'Fonte Local', url: `${origin}/movie/clip.mp4` }] },
      'addon/subtitles/movie/tt7654321.json': {
        subtitles: [
          { id: 'pt', lang: 'por', url: `${origin}/addon/pt.srt` },
          { id: 'en', lang: 'eng', url: `${origin}/addon/en.srt` },
        ],
      },
      'addon/pt.srt': srt('Olá, mar'),
      'addon/en.srt': srt('Hello, sea'),
    }),
  })
  if (!backend.mediaAvailable) return backend
  const media = join(backend.root, 'media')
  ffmpeg('-c:a', 'ac3', '-metadata:s:a:0', 'language=por', '-metadata:s:a:0', 'title=Dublado',
    '-metadata:s:a:1', 'language=eng', join(media, 'movie', FILE))
  mkdirSync(join(media, 'dual'))
  ffmpeg('-c:a', 'aac', '-f', 'hls', '-hls_time', '2', '-hls_list_size', '0',
    '-master_pl_name', 'master.m3u8', '-hls_segment_filename', join(media, 'dual', '%v-%03d.ts'),
    '-var_stream_map', 'v:0,agroup:som a:0,agroup:som,language:pt,default:yes a:1,agroup:som,language:en',
    join(media, 'dual', '%v.m3u8'))
  publishMovie(backend, FILE)
  return backend
}

/** Frequência dominante do som que o `<video>` toca, em Hz. */
async function tone(page: Page): Promise<number> {
  return page.evaluate(async () => {
    type Probe = { context: AudioContext; analyser: AnalyserNode; video: HTMLVideoElement }
    const holder = window as unknown as { toneProbe?: Probe }
    const video = document.querySelector('video')
    if (!video) return 0
    if (holder.toneProbe?.video !== video) {
      const context = new AudioContext()
      const analyser = context.createAnalyser()
      analyser.fftSize = 4096
      context.createMediaElementSource(video).connect(analyser)
      analyser.connect(context.destination)
      holder.toneProbe = { context, analyser, video }
    }
    const { context, analyser } = holder.toneProbe
    await context.resume()
    const bins = new Float32Array(analyser.frequencyBinCount)
    analyser.getFloatFrequencyData(bins)
    const peak = bins.reduce((best, value, index) => value > bins[best] ? index : best, 0)
    return bins[peak] > -80 ? Math.round(peak * context.sampleRate / analyser.fftSize) : 0
  })
}

const hears = (page: Page, frequency: number) => expect
  .poll(async () => Math.abs(await tone(page) - frequency), { timeout: 20_000 }).toBeLessThan(30)

const position = (page: Page) => page.getByRole('slider', { name: 'Posição do vídeo' })
  .getAttribute('aria-valuenow').then(Number)

async function choose(page: Page, menu: string, option: string) {
  await page.mouse.move(400, 300)
  await page.mouse.move(420, 320)
  await page.getByRole('button', { name: menu, exact: true }).click()
  await page.getByRole('menuitemradio', { name: option }).click()
}

async function openMovie(page: Page) {
  await page.evaluate(() => { location.hash = '#/cinema' })
  await page.getByRole('button', { name: /Filme Clássico/ }).first().click()
  await page.getByRole('dialog').getByRole('button', { name: /^Assistir/ }).click()
}

test.describe('no navegador', () => {
  let backend: RealBackend
  test.beforeAll(async () => {
    test.setTimeout(90_000)
    backend = await start()
  })
  test.afterAll(async () => { await backend?.close() })
  test.beforeEach(() => { test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia') })
  test.afterEach(async ({ page: _page }, testInfo) => {
    if (testInfo.status !== testInfo.expectedStatus) {
      await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
    }
  })

  test('filme com dublado e original troca o som no ponto em que está e lembra a escolha', async ({ page }) => {
    test.setTimeout(90_000)
    await page.goto(`${backend.baseUrl}/app/`)
    await openMovie(page)
    await hears(page, DUBBED)
    await expect.poll(() => position(page)).toBeGreaterThanOrEqual(3)
    const before = await position(page)
    await choose(page, 'Faixa de áudio', 'Inglês')
    await hears(page, ORIGINAL)
    const after = await position(page)
    expect(after).toBeGreaterThanOrEqual(before)
    expect(after).toBeLessThan(before + 15)

    await page.goto(`${backend.baseUrl}/app/#/live`)
    await page.reload()
    await openMovie(page)
    await hears(page, ORIGINAL)
  })

  test('no celular em pé a lista de faixas cabe inteira na tela', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 320, height: 568 }, hasTouch: true, isMobile: true })
    const page = await context.newPage()
    await page.goto(`${backend.baseUrl}/app/`)
    await openMovie(page)
    await expect.poll(() => position(page), { timeout: 20_000 }).toBeGreaterThanOrEqual(1)
    const button = page.getByRole('button', { name: 'Faixa de áudio' })
    await page.locator('video').tap()
    await button.tap()
    for (const option of await page.getByRole('menuitemradio').all()) await expect(option).toBeInViewport({ ratio: 1 })
    const box = await page.getByRole('menu').boundingBox()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    await page.getByRole('menuitemradio', { name: 'Inglês' }).tap()
    await expect(page.getByRole('menu')).toHaveCount(0)
    await expect.poll(() => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0), { timeout: 20_000 }).toBeGreaterThan(1)
    await context.close()
  })

  test('canal HLS com duas faixas troca o som sem reabrir a fonte', async ({ page }) => {
    await page.goto(`${backend.baseUrl}/app/#/live/esportes`)
    await page.getByRole('button', { name: /Assistir Canal Dual/ }).first().click()
    await hears(page, DUBBED)
    const manifests = () => backend.originRequests().filter(request => request === 'GET /dual/master.m3u8').length
    const opened = manifests()
    await choose(page, 'Faixa de áudio', 'Inglês')
    await hears(page, ORIGINAL)
    await choose(page, 'Faixa de áudio', 'Português')
    await hears(page, DUBBED)
    expect(manifests()).toBe(opened)
  })

  test('legenda do addon aparece, troca de língua e desliga', async ({ page }) => {
    await page.goto(`${backend.baseUrl}/app/#/addons`)
    await page.getByLabel('URL do addon').fill(`${backend.originUrl}/addon/manifest.json`)
    await page.getByRole('button', { name: 'Instalar', exact: true }).click()
    await expect(page.getByText('Addon instalado.')).toBeVisible()
    await page.goto(`${backend.baseUrl}/app/#/cinema`)
    await page.getByRole('region', { name: 'Dos seus addons' }).getByRole('button', { name: 'Abrir Mar Sintético' }).click()
    await page.getByRole('dialog', { name: 'Detalhes de Mar Sintético' }).getByRole('button', { name: /Assistir Fonte Local/ }).click()
    await expect.poll(() => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0), { timeout: 20_000 }).toBeGreaterThan(0.3)

    const caption = page.getByTestId('subtitle-overlay')
    await expect(caption).toHaveCount(0)
    await choose(page, 'Legendas', 'Português')
    await expect(caption).toHaveText('Olá, mar')
    await choose(page, 'Legendas', 'Inglês')
    await expect(caption).toHaveText('Hello, sea')
    await choose(page, 'Legendas', 'Desligadas')
    await expect(caption).toHaveCount(0)
    expect(backend.originRequests()).toEqual(expect.arrayContaining(['GET /addon/pt.srt', 'GET /addon/en.srt']))
  })
})

test('o Electron troca a faixa do MKV pela conversão local', async () => {
  test.setTimeout(90_000)
  const backend = await start(8472)
  const profile = await mkdtemp(join(tmpdir(), 'hub-tracks-'))
  let app: ElectronApplication | undefined
  try {
    test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
    app = await _electron.launch({
      args: ['.', '--user-data-dir=' + profile, '--no-sandbox'],
      env: { ...process.env, STREAMWORKS_CLOSE_TO_TRAY: '0' },
    })
    const page = await app.firstWindow()
    await page.waitForURL(backend.baseUrl + '/app/')
    await openMovie(page)
    await expect.poll(() => position(page), { timeout: 20_000 }).toBeGreaterThanOrEqual(2)
    await choose(page, 'Faixa de áudio', 'Inglês')
    // O áudio de `iptv://` é de outra origem e o AudioContext não o lê.
    await expect.poll(() => page.evaluate(() => {
      const video = document.querySelector('video') as (HTMLVideoElement & { webkitAudioDecodedByteCount: number }) | null
      return Boolean(video?.src.includes('audio=1') && !video.error && video.currentTime > 1 && video.webkitAudioDecodedByteCount > 0)
    }), { timeout: 20_000 }).toBe(true)
  } finally {
    await app?.close()
    await backend.close()
    await rm(profile, { recursive: true, force: true })
  }
})
