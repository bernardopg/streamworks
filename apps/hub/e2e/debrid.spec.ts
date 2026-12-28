import { randomBytes } from 'node:crypto'
import { expect } from '@playwright/test'
import { test } from './coverage'
import { startRealBackend, type RealBackend } from './realBackend'

// ADD-07: um stream `infoHash` em cache na conta debrid toca como HTTP, no Hub
// de verdade contra o servidor real. A API do serviço são arquivos JSON na
// origem local; a chave é sorteada a cada execução.
const KEY = `chave-${randomBytes(12).toString('hex')}`
const READY = 'a'.repeat(40)
const movie = { id: 'tt7654321', type: 'movie', name: 'Lua Resolvida' }
let backend: RealBackend

test.beforeAll(async () => {
  backend = await startRealBackend({
    env: origin => ({ STREAMWORKS_DEBRID_TEST_ORIGIN: origin }),
    addonFiles: origin => ({
      'torrents/manifest.json': {
        id: 'org.invalid.torrents', version: '1.0.0', name: 'Cinema Torrents',
        resources: ['catalog', 'meta', 'stream'], types: ['movie'],
        catalogs: [{ id: 'filmes', type: 'movie', name: 'Fileira Torrents' }],
      },
      'torrents/catalog/movie/filmes.json': { metas: [movie] },
      'torrents/meta/movie/tt7654321.json': { meta: movie },
      'torrents/stream/movie/tt7654321.json': { streams: [{ name: 'Torrent Pronto', title: '1080p', infoHash: READY, fileIdx: 1 }] },
      'premiumize/account/info': { status: 'success', premium_until: 4_000_000_000 },
      'premiumize/cache/check': { status: 'success', response: [true] },
      'premiumize/transfer/directdl': {
        status: 'success',
        content: [
          { path: 'Lua/leia.txt', size: 10, link: `${origin}/movie/leia.txt` },
          { path: 'Lua/lua.mp4', size: 1000, link: `${origin}/movie/clip.mp4?assinatura=segredo-do-link` },
        ],
      },
    }),
  })
})

test.afterAll(async () => { await backend?.close() })

test.afterEach(async ({ page: _page }, testInfo) => {
  if (testInfo.status !== testInfo.expectedStatus) {
    await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
  }
})

test('chave definida na tela de addons, torrent em cache toca como HTTP', async ({ page }) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  await page.goto(`${backend.baseUrl}/app/#/addons`)
  await page.getByLabel('URL do addon').fill(`${backend.originUrl}/torrents/manifest.json`)
  await page.getByRole('button', { name: 'Instalar', exact: true }).click()
  await expect(page.getByText('Addon instalado.')).toBeVisible()

  await page.getByText('Contas debrid', { exact: true }).click()
  await page.getByRole('button', { name: 'Definir chave Premiumize' }).click()
  await page.getByLabel('Chave de API Premiumize').fill(KEY)
  await page.getByRole('button', { name: 'Guardar chave' }).click()
  await page.getByRole('button', { name: 'Testar chave Premiumize' }).click()
  await expect(page.getByText(/^Conta ativa\./)).toBeVisible()
  expect(await page.content()).not.toContain(KEY)

  await page.goto(`${backend.baseUrl}/app/#/cinema`)
  await page.getByRole('region', { name: 'Dos seus addons' }).getByRole('button', { name: 'Abrir Lua Resolvida' }).click()
  const details = page.getByRole('dialog', { name: 'Detalhes de Lua Resolvida' })
  await expect(details.getByText('Em cache')).toBeVisible()
  await details.getByRole('button', { name: 'Assistir Torrent Pronto' }).click()
  await expect.poll(
    () => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0),
    { timeout: 20_000 },
  ).toBeGreaterThan(0.5)

  expect(backend.originRequests()).toContain('POST /premiumize/transfer/directdl')
  expect(backend.originRequests()).toContain('GET /movie/clip.mp4')
  // Nem a chave nem o link assinado ficam em log ou no que o navegador guarda.
  const stored = await page.evaluate(() => JSON.stringify({ ...localStorage }))
  for (const text of [backend.serverLog(), stored]) {
    expect(text).not.toContain(KEY)
    expect(text).not.toContain('segredo-do-link')
  }
})
