import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, type Browser, type Page } from '@playwright/test'
import { test } from './coverage'
import { publishMovie, startRealBackend, type RealBackend } from './realBackend'

// ADD-11: dois aparelhos (dois contextos de navegador, sem nada em comum além do
// servidor real). Pausar num e continuar no outro do mesmo ponto.
let backend: RealBackend

const SERIES = 'tt7654321'
const video = (episode: number) => ({ id: `${SERIES}:1:${episode}`, title: `Parte ${episode}`, season: 1, episode, released: '2020-01-01T00:00:00Z' })
const series = { id: SERIES, type: 'series', name: 'Maré Sintética' }

test.describe.configure({ mode: 'serial' })

test.beforeAll(async () => {
  backend = await startRealBackend({
    addonFiles: origin => ({
      'bom/manifest.json': {
        id: 'org.invalid.series', version: '1.0.0', name: 'Séries Boas', resources: ['catalog', 'meta', 'stream'], types: ['series'],
        catalogs: [{ id: 'todas', type: 'series', name: 'Todas' }],
      },
      'bom/catalog/series/todas.json': { metas: [series] },
      [`bom/meta/series/${SERIES}.json`]: { meta: { ...series, videos: [video(1), video(2)] } },
      ...Object.fromEntries([1, 2].map(episode => [
        `bom/stream/series/${SERIES}:1:${episode}.json`,
        { streams: [{ name: 'Fonte Local', url: `${origin}/movie/longo.mp4?ep=${episode}` }] },
      ])),
    }),
  })
  if (!backend.mediaAvailable) return
  // Abaixo de 30 s não há "continuar": o clipe padrão, de 6 s, não serve.
  const dir = join(backend.root, 'media', 'movie')
  const made = spawnSync('ffmpeg', ['-v', 'error', '-nostdin', '-stream_loop', '19', '-i', join(dir, 'clip.mp4'),
    '-t', '120', '-c', 'copy', '-movflags', '+faststart', join(dir, 'longo.mp4')], { encoding: 'utf8' })
  expect(made.status, made.stderr).toBe(0)
  publishMovie(backend, 'longo.mp4')
})

test.afterAll(async () => { await backend?.close() })

test.beforeEach(() => { test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia') })

test.afterEach(async ({ page: _page }, testInfo) => {
  if (testInfo.status !== testInfo.expectedStatus) {
    await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
  }
})

const position = (page: Page) => page.evaluate(() =>
  Number(document.querySelector('[aria-label="Posição do vídeo"]')?.getAttribute('aria-valuenow') ?? 0))

async function playingFrom(page: Page, target: number) {
  await expect.poll(async () => {
    const now = await position(page)
    return now >= target - 1 && now <= target + 12 && await page.evaluate(() => {
      const element = document.querySelector('video')
      return Boolean(element && !element.paused && !element.seeking && element.getVideoPlaybackQuality().totalVideoFrames > 2)
    })
  }, { timeout: 25_000 }).toBe(true)
}

async function seek(page: Page, target: number) {
  const slider = page.getByRole('slider', { name: 'Posição do vídeo' })
  await expect(slider).toHaveAttribute('aria-valuemax', '120', { timeout: 20_000 })
  await page.mouse.move(400, 300)
  await slider.hover()
  const box = (await slider.boundingBox())!
  await slider.click({ position: { x: box.width * target / 120, y: box.height / 2 } })
  await playingFrom(page, target)
}

/** Pausa e espera o servidor confirmar; devolve o ponto que ele guardou. */
async function pause(page: Page): Promise<number> {
  const saved = page.waitForResponse(response =>
    response.url().endsWith('/api/preferences') && Boolean(response.request().postDataJSON()?.progress))
  await page.evaluate(() => document.querySelector('video')?.pause())
  const { progress } = await (await saved).json() as { progress: Record<string, { position: number }> }
  return Object.values(progress)[0].position
}

async function device(browser: Browser): Promise<Page> {
  const context = await browser.newContext()
  const page = await context.newPage()
  await page.goto(`${backend.baseUrl}/app/#/cinema`)
  return page
}

const stored = () => JSON.parse(backend.readRootFile('data/hub-preferences.json') ?? '{}') as {
  updated_at: number
  progress: Record<string, { position: number; finished: boolean }>
}

test('filme pausado num aparelho continua do mesmo ponto no outro', async ({ browser }) => {
  test.setTimeout(90_000)
  const phone = await device(browser)
  const tv = await device(browser)
  try {
    // A TV já está aberta quando o celular pausa.
    await expect(tv.getByRole('button', { name: /Filme Clássico/ }).first()).toBeVisible()
    await phone.getByRole('button', { name: /Filme Clássico/ }).first().click()
    await phone.getByRole('dialog').getByRole('button', { name: /^Assistir/ }).click()
    await playingFrom(phone, 1)
    await seek(phone, 60)
    const point = await pause(phone)
    expect(point).toBeGreaterThan(55)

    // Voltar à página busca o que mudou.
    await tv.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
    await tv.getByRole('button', { name: 'Continuar Filme Clássico' }).click()
    await playingFrom(tv, point)
    expect(Object.keys(stored().progress)).toHaveLength(1)
    expect(JSON.stringify(stored().progress)).not.toContain(backend.originUrl)
  } finally {
    await phone.context().close()
    await tv.context().close()
  }
})

test('episódio de addon continua no outro sem a URL e, visto até o fim, sugere o próximo', async ({ browser }) => {
  test.setTimeout(120_000)
  const phone = await device(browser)
  const tv = await device(browser)
  try {
    await phone.goto(`${backend.baseUrl}/app/#/addons`)
    await phone.getByLabel('URL do addon').fill(`${backend.originUrl}/bom/manifest.json`)
    await phone.getByRole('button', { name: 'Instalar', exact: true }).click()
    await expect(phone.getByText('Séries Boas').first()).toBeVisible()
    await phone.goto(`${backend.baseUrl}/app/#/cinema`)
    await phone.getByRole('button', { name: 'Abrir Maré Sintética' }).click()
    await phone.getByRole('button', { name: /Parte 1/ }).click()
    await phone.getByRole('button', { name: 'Assistir Fonte Local' }).click()
    await playingFrom(phone, 1)
    await seek(phone, 50)
    const point = await pause(phone)
    const raw = backend.readRootFile('data/hub-preferences.json')!
    expect(JSON.stringify(stored().progress)).not.toContain('longo.mp4')
    expect(raw).toContain(`addon:episode:${SERIES}:1:1`)

    await tv.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
    await tv.getByRole('button', { name: 'Continuar Maré Sintética · T1E1' }).click()
    await playingFrom(tv, point)
    // Em andamento, a série está em "Continuar assistindo" e só lá.
    await expect(phone.getByRole('region', { name: 'Próximos episódios' })).toHaveCount(0)

    await seek(tv, 117)
    await expect.poll(() => stored().progress[`addon:episode:${SERIES}:1:1`].finished, { timeout: 30_000 }).toBe(true)

    // No primeiro aparelho a série troca de fileira e o episódio 2 abre.
    await phone.getByLabel('Fechar player', { exact: true }).click()
    await phone.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
    const next = phone.getByRole('region', { name: 'Próximos episódios' })
    await expect(next.getByRole('button', { name: /Maré Sintética, T1E2 · Parte 2/ })).toBeVisible()
    await expect(phone.getByRole('button', { name: 'Continuar Maré Sintética · T1E1' })).toHaveCount(0)
    await next.getByRole('button').click()
    await playingFrom(phone, 1)
  } finally {
    await phone.context().close()
    await tv.context().close()
  }
})

test('exportar e importar pela tela mostra o resumo e não apaga nada', async ({ page }) => {
  await page.goto(`${backend.baseUrl}/app/#/operations/settings`)
  await page.getByRole('main').getByRole('button', { name: 'Biblioteca', exact: true }).click()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Exportar biblioteca' }).click()
  const path = await (await download).path()
  const text = readFileSync(path, 'utf8')
  expect(text).not.toContain('longo.mp4')
  const document = JSON.parse(text) as { version: number; progress: Record<string, object> }
  expect(document.version).toBe(1)
  document.progress['addon:movie:tt1234567'] = { updated_at: 1, position: 60, duration: 100, title: 'Lua', kind: 'movie' }

  const before = stored().progress
  await page.getByLabel('Arquivo da biblioteca').setInputFiles({
    name: 'biblioteca.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(document)),
  })
  await expect(page.getByRole('region', { name: 'Resumo da importação' })).toContainText('Progresso: 1 título novo')
  expect(stored().progress).toEqual(before)
  await page.getByRole('button', { name: 'Confirmar importação' }).click()
  await expect(page.getByRole('status').filter({ hasText: '1 título atualizado' })).toBeVisible()
  expect(stored().progress).toMatchObject({ ...before, 'addon:movie:tt1234567': { position: 60 } })
})
