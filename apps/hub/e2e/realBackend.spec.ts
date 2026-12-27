import { expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { publishMovie, startRealBackend, type RealBackend } from './realBackend'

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
  await sidebar.getByText('Categorias de TV').click()
  await expect(sidebar.getByRole('button', { name: 'Notícias 1 canais' })).toBeVisible()
  await expect(sidebar.getByRole('button', { name: /Filmes e Séries/ })).toHaveCount(0)

  await sidebar.getByRole('button', { name: 'Esportes 1 canais' }).click()
  await expect(page).toHaveURL(/#\/live\/esportes$/)
  await expect(page.getByRole('button', { name: /Assistir Esporte Um/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /Assistir Notícias do Dia/ })).toHaveCount(0)
})

test('busca global consulta o servidor e acha pelo nome sem acento', async ({ page }) => {
  await openHub(page)
  await page.keyboard.press('/')
  await page.getByLabel('Buscar por canal, filme ou série').fill('noticias')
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

test('playlists contam os canais da geração e o arquivo publicado é servido', async ({ page }) => {
  await openHub(page, '#/playlists')
  await expect(page.getByRole('heading', { name: 'Playlists' })).toBeVisible()
  // A seleção funciona mesmo sem links de exportação pública.
  const active = page.getByRole('switch', { name: /Todos os canais validados/ })
  await expect(active).toBeChecked()
  await expect(page.getByRole('link', { name: /Baixar/ })).toHaveCount(0)
  const all = page.getByRole('listitem').filter({ has: active })
  await expect(all).toContainText('2 canais')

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

for (const [tab, singular, title, fields, file, line] of [
  ['Filtros', 'filtro', 'Novo filtro', { 'Expressão regular': 'teste-e2e\\s*canal' }, 'config/filters.txt', 'teste-e2e\\s*canal'],
  ['Hosts bloqueados', 'host', 'Novo host', { Host: 'cdn.e2e.test' }, 'config/blocked_hosts.txt', 'cdn.e2e.test'],
  ['Fontes', 'fonte', 'Nova fonte', { Nome: 'br-e2e', 'URL da lista': 'https://e2e.test/lista.m3u', Grupo: 'country/br/e2e' },
    'config/sources.txt', 'br-e2e|https://e2e.test/lista.m3u|country/br/e2e'],
  ['Aliases de logo', 'alias', 'Novo alias', { País: 'br', Slug: 'canal-e2e', 'URL do logo': 'https://e2e.test/logo.png' },
    'config/logo_aliases.txt', 'https://e2e.test/logo.png'],
  ['EPGs', 'guia', 'Novo guia', { Nome: 'guia-e2e', URL: 'https://e2e.test/guia.xml' }, 'config/epgs.txt', 'guia-e2e|https://e2e.test/guia.xml'],
  ['Descoberta', 'seed', 'Nova seed', { Nome: 'seed-e2e', URL: 'https://e2e.test/indice' }, 'config/discovery_seeds.txt', 'seed-e2e|https://e2e.test/indice'],
] as const) {
  test(`${tab}: item incluído na UI vai para ${file} e o desfazer restaura o arquivo`, async ({ page }) => {
    const before = backend.readRootFile(file)
    await openHub(page, '#/operations/settings')
    await page.getByRole('main').getByRole('button', { name: tab, exact: true }).click()
    await page.getByRole('button', { name: `Adicionar ${singular}` }).click()
    const editor = page.getByRole('dialog', { name: title })
    for (const [label, value] of Object.entries(fields)) {
      await editor.getByRole('textbox', { name: new RegExp(`^${label}( \\*)?$`) }).fill(value)
    }
    await editor.getByRole('button', { name: 'Adicionar', exact: true }).click()
    await expect(page.getByText('Item adicionado.')).toBeVisible()
    await expect.poll(() => backend.readRootFile(file)).toContain(line)

    // A inclusão fica no histórico com o nome do tipo.
    await page.getByRole('button', { name: 'Desfazer' }).click()
    await expect.poll(() => backend.readRootFile(file)).not.toContain(line)
    expect(backend.readRootFile(file)?.trimEnd()).toBe(before?.trimEnd())
    await page.getByRole('main').getByRole('button', { name: 'Histórico', exact: true }).click()
    await page.getByLabel('Tipo de alteração').selectOption({ label: tab === 'Descoberta' ? 'Seeds de descoberta' : tab })
    await expect(page.getByText(/· Inclusão$/).first()).toBeVisible()
    await expect(page.getByText(/· Exclusão$/).first()).toBeVisible()
  })
}

test('fonte criada na lista semanal vai para config/sources-vod.txt e não repete a URL diária', async ({ page }) => {
  await openHub(page, '#/operations/settings')
  const main = page.getByRole('main')
  await main.getByRole('button', { name: 'Fontes', exact: true }).click()
  await main.getByRole('button', { name: 'Semanal (Cinema)' }).click()
  const daily = (backend.readRootFile('config/sources.txt') ?? '').split('\n')
    .find(line => /^[^#|]+\|https?:/.test(line))!.split('|')[1]
  await main.getByRole('button', { name: 'Adicionar fonte' }).click()
  const editor = page.getByRole('dialog', { name: 'Nova fonte do Cinema' })
  await editor.getByLabel(/^Nome/).fill('cinema-e2e')
  await editor.getByLabel(/^URL/).fill(daily)
  await editor.getByRole('button', { name: 'Adicionar', exact: true }).click()
  await expect(editor.getByText(/já usa esta URL em sources\.txt/)).toBeVisible()
  await editor.getByLabel(/^URL/).fill('https://e2e.test/filmes.m3u')
  await editor.getByRole('button', { name: 'Adicionar', exact: true }).click()
  await expect(page.getByText('Item adicionado.')).toBeVisible()
  expect(backend.readRootFile('config/sources-vod.txt')).toContain('cinema-e2e|https://e2e.test/filmes.m3u')
  expect(backend.readRootFile('config/sources.txt')).not.toContain('cinema-e2e')
})

test('Cinema sem catálogo VOD explica a ausência em vez de quebrar', async ({ page }) => {
  await openHub(page, '#/cinema')
  await expect(page.getByRole('heading', { name: 'Cinema ainda vazio' })).toBeVisible()
  await page.getByRole('link', { name: 'Abrir o Pipeline' }).click()
  await expect(page).toHaveURL(/#\/operations\/pipeline$/)
  await expect(page.getByRole('button', { name: /^Filmes e séries/ })).toBeEnabled()
})

test('MP4 do Cinema sincroniza, toca e fica fora da busca ao vivo', async ({ page, browser }) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  publishMovie(backend)
  await openHub(page, '#/cinema')
  await page.getByRole('button', { name: /Filme Clássico/ }).first().click()
  const dialog = page.getByRole('dialog')
  const saved = page.waitForResponse(res =>
    res.url().endsWith('/api/preferences') && res.request().method() === 'POST' &&
    res.request().postDataJSON().preferences?.workspace?.saved?.length === 1)
  await dialog.getByRole('button', { name: 'Minha lista', exact: true }).click()
  const document = await (await saved).json()
  expect(document.saved).toBe(true)
  expect(document.preferences.workspace.saved[0].item).toMatchObject({ title: 'Filme Clássico', url: '' })

  // Um contexto limpo não pode contar com o localStorage da primeira página.
  const phone = await browser.newPage({ viewport: { width: 375, height: 812 }, hasTouch: true })
  try {
    await openHub(phone, '#/list')
    await phone.getByRole('button', { name: 'Filme Clássico', exact: true }).click()
    await waitForPlayback(phone)
  } finally {
    await phone.close()
  }
  await dialog.getByRole('button', { name: /^Assistir/ }).click()
  await waitForPlayback(page)
  expect(backend.originRequests()).toContain('GET /movie/clip.mp4')
  const live = await page.request.get(`${backend.baseUrl}/api/channel-groups?playlists=functional&q=Clássico`)
  expect(await live.json()).toMatchObject({ total: 0, groups: [] })
})
