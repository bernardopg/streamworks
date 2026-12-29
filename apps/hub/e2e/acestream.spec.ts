import { expect } from '@playwright/test'
import { startAcestreamEngine, type AcestreamEngine } from './acestreamEngine'
import { test } from './coverage'
import { startRealBackend, type RealBackend } from './realBackend'

// ADD-21: `acestream://` toca pelo motor do usuário, no Hub de verdade contra o
// servidor real, e aparece desabilitado sem o motor. O motor é sintético.
const movie = { id: 'tt7654321', type: 'movie', name: 'Jogo Sintético' }
let backend: RealBackend
let engine: AcestreamEngine

test.beforeAll(async () => {
  backend = await startRealBackend({
    addonFiles: () => ({
      'esporte/manifest.json': {
        id: 'org.invalid.esporte', version: '1.0.0', name: 'Esporte Sintético',
        resources: ['catalog', 'meta', 'stream'], types: ['movie'],
        catalogs: [{ id: 'jogos', type: 'movie', name: 'Fileira de Jogos' }],
      },
      'esporte/catalog/movie/jogos.json': { metas: [movie] },
      'esporte/meta/movie/tt7654321.json': { meta: movie },
      'esporte/stream/movie/tt7654321.json': { streams: [{ name: 'Ao vivo P2P', url: `acestream://${'c'.repeat(40)}` }] },
    }),
  })
  engine = await startAcestreamEngine(backend.root)
})

test.afterAll(async () => {
  await engine?.close()
  await backend?.close()
})

test.afterEach(async ({ page: _page }, testInfo) => {
  if (testInfo.status !== testInfo.expectedStatus) {
    await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
  }
})

test('sem motor fica desabilitado; com ele toca, e fechar encerra a sessão', async ({ page }) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  const addons = `${backend.baseUrl}/app/#/addons`
  const open = async () => {
    await page.goto(`${backend.baseUrl}/app/#/cinema`)
    await page.getByRole('region', { name: 'Dos seus addons' }).getByRole('button', { name: 'Abrir Jogo Sintético' }).click()
    return page.getByRole('dialog', { name: 'Detalhes de Jogo Sintético' })
  }
  await page.goto(addons)
  await page.getByLabel('URL do addon').fill(`${backend.originUrl}/esporte/manifest.json`)
  await page.getByRole('button', { name: 'Instalar', exact: true }).click()
  await expect(page.getByText('Addon instalado.')).toBeVisible()

  const without = await open()
  await expect(without.getByText('nenhum motor AceStream configurado')).toBeVisible()
  await expect(without.getByText('Indisponível')).toBeVisible()
  await expect(without.getByRole('button', { name: 'Assistir Ao vivo P2P' })).toHaveCount(0)

  await page.goto(addons)
  await page.reload()
  await page.getByText('Motor AceStream', { exact: true }).click()
  await expect(page.getByText(/IP da máquina do motor fica visível/)).toBeVisible()
  await page.getByRole('button', { name: 'Definir motor' }).click()
  await page.getByLabel('Endereço do motor AceStream').fill(engine.url)
  await page.getByRole('button', { name: 'Guardar endereço' }).click()
  await page.getByRole('button', { name: 'Testar motor' }).click()
  await expect(page.getByText('Motor respondeu (versão 3.2.3).')).toBeVisible()
  expect(await page.content()).not.toContain(engine.url)
  // Definir e testar não abrem transmissão.
  expect(engine.requests()).not.toContain('/ace/manifest.m3u8')

  const asked: string[] = []
  page.on('request', request => asked.push(request.url()))
  const details = await open()
  await expect(details.getByText('AceStream', { exact: true })).toBeVisible()
  await expect(details.getByText(/IP da máquina do motor fica visível/)).toBeVisible()
  await details.getByRole('button', { name: 'Assistir Ao vivo P2P' }).click()
  await expect.poll(
    () => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0),
    { timeout: 20_000 },
  ).toBeGreaterThan(0.5)
  // O navegador só fala com o servidor.
  expect(asked.some(url => url.includes('/api/addons/acestream/'))).toBe(true)
  expect(asked.filter(url => url.startsWith(engine.url))).toEqual([])

  expect(engine.requests()).not.toContain('/ace/cmd/x/s1?method=stop')
  await page.getByLabel('Fechar player', { exact: true }).click()
  await expect.poll(() => engine.requests()).toContain('/ace/cmd/x/s1?method=stop')
  expect(backend.serverLog()).not.toContain(engine.url)
})
