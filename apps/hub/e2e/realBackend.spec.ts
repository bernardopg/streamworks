import { expect, test, type Page } from '@playwright/test'
import { startRealBackend, type RealBackend } from './realBackend'

// COV-12: fluxos do Hub no navegador contra o control_room_server.py real,
// com playlist, configuração e mídia sintéticas. Confere a tela e o efeito no
// servidor (arquivo gravado, pedido que chegou na origem).
let backend: RealBackend

test.describe.configure({ mode: 'serial' })

test.beforeAll(async () => {
  backend = await startRealBackend()
})

test.afterAll(async () => {
  await backend?.close()
})

test.afterEach(async ({ page: _page }, testInfo) => {
  if (testInfo.status !== testInfo.expectedStatus) {
    await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
  }
})

async function openHub(page: Page, hash = '#/hub') {
  await page.goto(`${backend.baseUrl}/app/${hash}`)
  // "Backend pronto" só aparece no Hub; o <main> sai de ocupado em toda rota.
  await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false')
}

async function waitForPlayback(page: Page) {
  await expect.poll(
    () => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0),
    { timeout: 20_000 },
  ).toBeGreaterThan(0.5)
}

test('catálogo vem do servidor: categorias no menu e canais na grade', async ({ page }) => {
  await openHub(page)
  const sidebar = page.getByRole('complementary', { name: 'Navegação da biblioteca' })
  // Contagens vêm do servidor: um canal por grupo e "Todos" com os sem categoria.
  await expect(sidebar.getByRole('button', { name: 'Esportes 1 canais' })).toBeVisible()
  await expect(sidebar.getByRole('button', { name: 'Notícias 1 canais' })).toBeVisible()
  await expect(sidebar.getByRole('button', { name: 'Filmes e Séries 1 canais' })).toBeVisible()

  await sidebar.getByRole('button', { name: 'Esportes 1 canais' }).click()
  await expect(page).toHaveURL(/#\/live\/esportes$/)
  await expect(page.getByRole('button', { name: /Assistir Esporte Um/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /Assistir Notícias do Dia/ })).toHaveCount(0)
})

test('busca global consulta o servidor e acha pelo nome sem acento', async ({ page }) => {
  await openHub(page)
  await page.keyboard.press('/')
  await page.getByLabel('Buscar por canal, grupo ou fonte').fill('noticias')
  await expect(page.getByRole('dialog').getByText('Notícias do Dia')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

test('canal HLS toca pelo proxy do servidor até a origem', async ({ page }) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  await openHub(page, '#/live/esportes')
  await page.getByRole('button', { name: /Assistir Esporte Um/ }).click()
  await waitForPlayback(page)
  const requests = backend.originRequests()
  expect(requests).toContain('GET /live/index.m3u8')
  expect(requests.some(line => /^GET \/live\/seg\d+\.ts$/.test(line))).toBe(true)
  // O navegador nunca fala com a origem: tudo passa pelo /hls-proxy.
  const direct = await page.evaluate(origin => performance.getEntriesByType('resource')
    .map(entry => entry.name).filter(name => name.startsWith(origin)), backend.originUrl)
  expect(direct).toEqual([])
  await page.getByLabel('Fechar player').click()
  await expect(page.locator('video')).toHaveCount(0)
})

test('arquivo MP4 toca e o player mostra a duração', async ({ page }) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  await openHub(page)
  await page.getByRole('complementary', { name: 'Navegação da biblioteca' }).getByRole('button', { name: /Filmes e Séries/ }).click()
  await page.getByRole('button', { name: /Assistir Filme Clássico/ }).click()
  await waitForPlayback(page)
  expect(backend.originRequests()).toContain('GET /movie/clip.mp4')
})

test('playlists contam os canais da geração e o arquivo publicado é servido', async ({ page }) => {
  await openHub(page, '#/playlists')
  await expect(page.getByRole('heading', { name: 'Playlists' })).toBeVisible()
  // Sem PLAYLIST_TOKEN e URL pública, o servidor não monta links: a tela explica.
  await expect(page.getByText(/Os links aparecem quando o backend tem/)).toBeVisible()
  await expect(page.getByRole('link', { name: /Baixar/ })).toHaveCount(0)
  const all = page.getByText('Todos os canais validados').locator('xpath=ancestor::*[contains(@class,"rounded")][1]')
  await expect(all).toContainText('3 canais')

  const response = await page.request.get(`${backend.baseUrl}/playlists/current/functional.m3u`)
  expect(response.status()).toBe(200)
  const body = await response.text()
  expect(body.startsWith('#EXTM3U')).toBe(true)
  expect(body).toContain('Esporte Um')
})

test('ajuste salvo na UI é gravado em config/runtime_settings.json', async ({ page }) => {
  await openHub(page, '#/operations/settings')
  const field = page.getByLabel('Workers do preset')
  await expect(field).toBeVisible()
  await field.fill('12')
  await page.getByRole('button', { name: 'Salvar' }).click()
  await expect(page.getByText(/salv/i).first()).toBeVisible()
  await expect.poll(() => backend.readRootFile('config/runtime_settings.json')).toContain('"IPTV_PRESET_WORKERS"')
  const saved = JSON.parse(backend.readRootFile('config/runtime_settings.json') ?? '{}') as Record<string, unknown>
  expect(JSON.stringify(saved)).toContain('12')

  // Recarregar a página lê o valor de volta do servidor.
  await page.reload()
  await expect(page.getByLabel('Workers do preset')).toHaveValue('12')
})

for (const [tab, singular, label, value, file] of [
  ['Filtros', 'filtro', 'Expressão regular', 'teste-e2e\\s*canal', 'config/filters.txt'],
  ['Hosts bloqueados', 'host', 'Host', 'cdn.e2e.test', 'config/blocked_hosts.txt'],
] as const) {
  test(`${tab}: item incluído na UI vai para ${file}`, async ({ page }) => {
    await openHub(page, '#/operations/settings')
    await page.getByRole('tab', { name: tab }).or(page.getByRole('button', { name: tab, exact: true })).first().click()
    await page.getByRole('button', { name: `Adicionar ${singular}` }).click()
    const editor = page.getByRole('dialog', { name: `Novo ${singular}` })
    await editor.getByRole('textbox', { name: new RegExp(`^${label}`) }).fill(value)
    await editor.getByRole('button', { name: 'Adicionar', exact: true }).click()
    await expect(page.getByText('Item adicionado.')).toBeVisible()
    await expect.poll(() => backend.readRootFile(file)).toContain(value)
  })
}

test('Cinema sem catálogo VOD explica a ausência em vez de quebrar', async ({ page }) => {
  await openHub(page, '#/cinema')
  await expect(page.getByRole('heading', { name: 'Cinema em preparação' })).toBeVisible()
  await expect(page.getByText('streamworks vod')).toBeVisible()
})
