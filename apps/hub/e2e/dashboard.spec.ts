import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, test, type Page } from '@playwright/test'

// COV-11: com DASHBOARD_COVERAGE_DIR, cada teste grava a cobertura V8 do
// app.js; tools/coverage/coverage_dashboard.sh a converte em LCOV.
const coverageDir = process.env.DASHBOARD_COVERAGE_DIR
test.beforeEach(async ({ page, browserName }) => {
  if (coverageDir && browserName === 'chromium') {
    await page.coverage.startJSCoverage({ resetOnNavigation: false })
  }
})
test.afterEach(async ({ page, browserName }, testInfo) => {
  if (!coverageDir || browserName !== 'chromium') return
  const entries = (await page.coverage.stopJSCoverage()).filter(entry =>
    entry.url.endsWith('/app.js'))
  mkdirSync(coverageDir, { recursive: true })
  const name = testInfo.titlePath.join(' ').replace(/[^\w-]+/g, '_').slice(0, 120)
  writeFileSync(resolve(coverageDir, `${name}-${testInfo.retry}.json`), JSON.stringify(entries))
})

// Executa os assets reais do dashboard (raiz da control-room) com um payload
// determinístico e uma API dublada, sem acessar streams, o backend de
// produção nem CDNs no CI.
const dashboardDir = resolve(import.meta.dirname, '../../../src/reporting/dashboard')
const baseUrl = 'http://dashboard.test'

const channels = Array.from({ length: 150 }, (_, i) => ({
  id: `c${i}`,
  title: `Canal ${String(i).padStart(4, '0')}`,
  url: `https://streams.test/${i}.mp4`,
  logo: '',
  group: i % 2 ? 'Esportes' : 'Notícias',
  source: 'fonte-teste',
  quality: 'HD',
  catalog: { country: 'br' },
}))

const payload = {
  generated_at: '2026-12-01T18:06:00-03:00',
  run_id: 'abcdef12-0000-0000-0000-000000000000',
  library: { label: 'functional.m3u', entries: 42225, embedded: 30 },
  metrics: {
    sources_total: 1736, merged_entries: 1568281, normalized_entries: 110170,
    validated_entries: 41698, published_entries: 42225, profiles_total: 2,
    hysteresis_held: 527, logos_accessible: 21111,
  },
  validation: {
    tested_total: 50891, tested_success_rate: 81.94, fresh_tested: 26749, cache_hits: 24142,
    not_tested: 59279,
    top_failures: [
      { detail: '[http] failure=content_invalid; html response', count: 2042 },
      { detail: '[slow-lane] timeout', count: 1465 },
    ],
  },
  profiles: [
    { slug: 'brasil-todos', title: 'Brasil · Todos os canais', section: 'Brasil', entries: 3416, description: 'Fontes brasileiras.' },
    { slug: 'mundo-esportes', title: 'Mundo · Esportes', section: 'Conteúdo', entries: 1329, description: '' },
  ],
  entries: Array.from({ length: 30 }, (_, i) => ({
    display: `Amostra ${String(i).padStart(2, '0')}`, title: `Amostra ${i}`,
    url: `https://streams.test/s${i}.mp4`, group: 'Esportes', source: 'fonte-teste', host: 'streams.test',
  })),
  ranking: [
    { source: 'fonte-boa', valid: 90, invalid: 10, success_rate: 90, score: 90, fresh_uptime_30d: 80 },
    { source: 'fonte-ruim', valid: 5, invalid: 95, success_rate: 5, score: 2, fresh_uptime_30d: 3 },
  ],
  fetch: [
    { group: 'country/br', name: 'fonte-boa', status: 'ok', lines: 520 },
    { group: 'country/br', name: 'fonte-lenta', status: 'backoff', lines: 0 },
  ],
  history: [
    { date: '2026-11-30', generated_at: '2026-11-30T04:00:00Z', valid: 14366, success_rate: 55, run_id: 'old' },
    {
      date: '2026-12-01', generated_at: '2026-12-01T21:06:00Z', valid: 41698, success_rate: 81.9,
      run_id: 'abcdef12-0000-0000-0000-000000000000', run_kind: 'daily', preset: 'sweet-full',
    },
  ],
  performance: {
    status: 'critical', quality_score: 30,
    vs_previous: { valid_delta: 27332, valid_delta_pct: 190.25, success_rate_delta_pp: 26.4 },
    alerts: [{ level: 'critical', message: 'Catálogo em degradação' }],
  },
  source_health: { fetch_total: 1736, fetch_usable: 1724, fetch_failed: 1, fetch_recovered: 19 },
  stage_durations_seconds: { fetch: 51.5, merge: 2666.7, validate: 16759.8 },
}

type ApiOverride = unknown | ((url: URL) => unknown)

async function openDashboard(
  page: Page,
  hash = '',
  {
    online = true,
    data = payload as unknown,
    api = {} as Record<string, ApiOverride>,
    chart = true,
  } = {},
) {
  const template = readFileSync(resolve(dashboardDir, 'index.html'), 'utf8')
  // O template publicado carrega cada script de CDN com versão fixa e SRI.
  const cdnScripts = template.match(/<script\s[^>]*src="https:\/\/[^"]+"[^>]*>/g) ?? []
  expect(cdnScripts.length).toBeGreaterThan(0)
  for (const tag of cdnScripts) {
    expect(tag).toMatch(/integrity="sha384-[A-Za-z0-9+/=]+"/)
    expect(tag).not.toContain('@latest')
  }
  const replacements: Record<string, string> = {
    STYLES_HREF: '/styles.css', APP_HREF: '/app.js', GENERATED_AT: payload.generated_at,
    PAYLOAD_B64: Buffer.from(JSON.stringify(data)).toString('base64'),
  }
  // Os dublês abaixo não têm o mesmo hash do arquivo real; sem tirar o
  // `integrity` só aqui, o navegador recusaria o script de teste.
  const html = template
    .replace(/\s+integrity="[^"]*"/g, '')
    .replace(/__([A-Z0-9_]+)__/g, (_, key: string) => replacements[key])
  await page.addInitScript(() => {
    const video = HTMLMediaElement.prototype
    Object.defineProperty(video, 'play', {
      value() { this.dataset.playCalls = String(Number(this.dataset.playCalls || 0) + 1); return Promise.resolve() },
    })
    Object.defineProperty(video, 'pause', { value() {} })
    Object.defineProperty(video, 'load', { value() {} })
  })
  await page.route('**/*', async route => {
    const url = new URL(route.request().url())
    const json = (body: unknown, status = 200) =>
      route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    if (url.origin === baseUrl) {
      if (url.pathname === '/') return route.fulfill({ contentType: 'text/html', body: html })
      if (url.pathname === '/app.js' || url.pathname === '/styles.css') {
        return route.fulfill({
          contentType: url.pathname.endsWith('.js') ? 'text/javascript' : 'text/css',
          body: readFileSync(resolve(dashboardDir, url.pathname.slice(1)), 'utf8'),
        })
      }
      if (!online) return json({ ok: false, error: 'offline' }, 503)
      if (url.pathname in api) {
        const value = api[url.pathname]
        const body = (typeof value === 'function' ? value(url) : value) as { ok?: boolean }
        return json(body, body.ok === false ? 500 : 200)
      }
      if (url.pathname === '/api/state') {
        return json({ ok: true, hls_proxy: true, mpv_available: false, backend_mode: 'docker-local' })
      }
      if (url.pathname === '/api/categories') {
        return json({ ok: true, categories: [{ slug: 'esportes', title: 'Esportes', count: 75 }] })
      }
      if (url.pathname === '/api/channels') {
        const q = (url.searchParams.get('q') ?? '').toLowerCase()
        const cat = url.searchParams.get('category') ?? ''
        const offset = Number(url.searchParams.get('offset') ?? 0)
        const limit = Number(url.searchParams.get('limit') ?? 50)
        const pool = channels.filter(c =>
          (!q || c.title.toLowerCase().includes(q)) && (!cat || c.group === 'Esportes'))
        return json({ ok: true, total: pool.length, offset, limit, channels: pool.slice(offset, offset + limit) })
      }
      if (url.pathname === '/api/kodi/status') return json({ ok: true, kodi: { kodi_binary: '' } })
      if (url.pathname === '/api/playlists') {
        return json({
          ok: true, links: true,
          playlists: [
            { slug: 'brasil-todos', title: 'Brasil · Todos os canais', section: 'Brasil', entries: 3416, url: 'https://gw.test/p/x/brasil-todos.m3u', description: '' },
            { slug: 'mundo-esportes', title: 'Mundo · Esportes', section: 'Conteúdo', entries: null, url: 'https://gw.test/p/x/mundo-esportes.m3u', description: '' },
          ],
        })
      }
      return json({ ok: false }, 404)
    }
    // Dublê do contrato de Chart.js: registra o resize feito após revelar os
    // canvases. O desenho real é conferido também na validação visual local.
    if (chart && url.hostname === 'cdn.jsdelivr.net' && url.pathname.includes('chart.js')) {
      return route.fulfill({ contentType: 'text/javascript', body: `
        window.Chart = class {
          constructor(canvas) { this.canvas = canvas; }
          resize() { this.canvas.dataset.resized = 'true'; }
          destroy() {}
        };
      ` })
    }
    return route.fulfill({ contentType: 'text/javascript', body: '' })
  })
  await page.goto(`${baseUrl}/${hash}`)
  await expect(page.locator('#backendPill')).toHaveAttribute('data-state', online ? 'online' : 'offline')
}

async function expectSection(page: Page, name: string) {
  await expect(page.locator(`[data-section-panel="${name}"]`)).toBeVisible()
  await expect(page.locator('.section-link[aria-current="page"]')).toHaveAttribute('data-section', name)
  await expect(page.locator('[data-section-panel]:visible')).toHaveCount(1)
}

test('Visão geral resume o run com números formatados em pt-BR', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await openDashboard(page)
  await expectSection(page, 'visao')
  await expect(page.locator('#runTitle')).toContainText('Run diário de')
  await expect(page.locator('#kpiGrid')).toContainText('42.225')
  await expect(page.locator('#kpiGrid')).toContainText('81,9%')
  await expect(page.locator('#kpiGrid')).toContainText('1.724/1.736')
  await expect(page.locator('#funnel')).toContainText('1.568.281')
  await expect(page.locator('#failureList')).toContainText('Página HTML no lugar do stream')
  await expect(page.locator('#stageList li')).toHaveCount(3)
  await expect(page.locator('#overviewAlerts')).toContainText('Catálogo em degradação')
  expect(errors).toEqual([])
})

test('Navegação preserva Voltar/Avançar, deep links e hashes antigos', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await openDashboard(page)
  await page.getByRole('button', { name: 'Fontes', exact: true }).click()
  await expectSection(page, 'fontes')
  await page.getByRole('button', { name: 'Histórico', exact: true }).click()
  await expectSection(page, 'historico')
  await page.goBack()
  await expectSection(page, 'fontes')
  await page.goBack()
  await expectSection(page, 'visao')
  await page.goForward()
  await expectSection(page, 'fontes')
  await page.goto(`${baseUrl}/#historico`)
  await page.reload()
  await expectSection(page, 'historico')
  for (const canvas of await page.locator('.chart-wrap canvas').all()) {
    await expect(canvas).toHaveAttribute('data-resized', 'true')
    const size = await canvas.boundingBox()
    expect(size?.width).toBeGreaterThan(0)
    expect(size?.height).toBeGreaterThan(0)
  }
  // Links antigos (#controle, #library) abrem a seção de canais.
  await page.goto(`${baseUrl}/#controle`)
  await expectSection(page, 'canais')
  await page.goto(`${baseUrl}/#library`)
  await expectSection(page, 'canais')
  expect(errors).toEqual([])
})

test('Canais pagina e busca pela API, toca pelo relay e navega com o teclado', async ({ page }) => {
  await openDashboard(page, '#canais')
  await expect(page.locator('#libraryCount')).toHaveText('60 de 150 canais')
  await expect(page.locator('#libraryNotice')).toBeHidden()
  await expect(page.locator('#playBtn')).toBeDisabled()
  const row = page.locator('#entryList .entry').nth(40)
  await row.scrollIntoViewIfNeeded()
  await row.click()
  await expect(page.locator('#playerTitle')).toHaveText('Canal 0040')
  await expect(page.locator('#player')).toHaveAttribute('data-play-calls', '1')
  await expect(page.locator('#player')).toHaveAttribute('src', /\/hls-proxy\?url=/)
  await page.keyboard.press('ArrowDown')
  await expect(page.locator('#playerTitle')).toHaveText('Canal 0041')
  await page.locator('#loadMoreBtn').click()
  await expect(page.locator('#libraryCount')).toHaveText('120 de 150 canais')
  await expect(page.locator('#entryList .entry.active')).toHaveText(/Canal 0041/)
  await page.locator('#search').fill('Canal 0050')
  await expect(page.locator('#entryList .entry')).toHaveCount(1)
  await page.locator('#search').fill('não existe')
  await expect(page.getByText('Nenhum canal para este filtro.')).toBeVisible()
  await expect(page.locator('#loadMoreBtn')).toBeHidden()
  await page.locator('#search').fill('')
  await page.locator('#categoryFilter').selectOption('esportes')
  await expect(page.locator('#libraryCount')).toHaveText('60 de 75 canais')
  // mpv e Kodi só aparecem quando o servidor os oferece.
  await expect(page.locator('#mpvBtn')).toBeHidden()
  await expect(page.locator('#kodiPanel')).toBeHidden()
})

test('Atalho / abre a busca e setas não tocam fora de Canais', async ({ page }) => {
  await openDashboard(page, '#fontes')
  await page.locator('h1').filter({ hasText: 'Fontes' }).click()
  await page.keyboard.press('ArrowDown')
  await expect(page.locator('#player')).not.toHaveAttribute('data-play-calls')
  await page.keyboard.press('/')
  await expectSection(page, 'canais')
  await expect(page.locator('#search')).toBeFocused()
})

test('Sem servidor, Canais usa a amostra embutida e Playlists o relatório', async ({ page }) => {
  await openDashboard(page, '#canais', { online: false })
  await expect(page.locator('#libraryNotice')).toBeVisible()
  await expect(page.locator('#libraryNotice')).toContainText('amostra de 30')
  await expect(page.locator('#libraryCount')).toHaveText('30 de 30 canais')
  await page.locator('#search').fill('amostra 07')
  await expect(page.locator('#entryList .entry')).toHaveCount(1)
  await page.getByRole('button', { name: 'Playlists', exact: true }).click()
  await expect(page.locator('#playlistNotice')).toBeVisible()
  await expect(page.locator('.playlist-card')).toHaveCount(2)
  await expect(page.locator('.playlist-card').first().getByRole('button', { name: 'Copiar link' })).toHaveCount(0)
})

test('Playlists agrupa por seção e marca as que ainda não foram geradas', async ({ page }) => {
  await openDashboard(page, '#playlists')
  await expect(page.getByRole('heading', { name: 'Brasil', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Conteúdo', exact: true })).toBeVisible()
  const pending = page.locator('.playlist-card.pending')
  await expect(pending).toHaveCount(1)
  await expect(pending).toContainText('no próximo run')
  await expect(pending.getByRole('button', { name: 'Copiar link' })).toBeDisabled()
  await page.locator('#playlistSearch').fill('esportes')
  await expect(page.locator('.playlist-card')).toHaveCount(1)
})

test('Fontes ordena, filtra e conserva cores semânticas', async ({ page }) => {
  await openDashboard(page, '#fontes')
  await expect(page.getByText('90,0%', { exact: true })).toHaveCSS('color', 'rgb(52, 211, 153)')
  await expect(page.getByText('5,0%', { exact: true })).toHaveCSS('color', 'rgb(251, 113, 133)')
  await page.getByRole('button', { name: 'Taxa' }).click()
  await expect(page.locator('#rankingTable tr').first()).toContainText('fonte-boa')
  await page.getByRole('button', { name: 'Taxa' }).click()
  await expect(page.locator('#rankingTable tr').first()).toContainText('fonte-ruim')
  await page.locator('#rankingSearch').fill('boa')
  await expect(page.locator('#rankingTable tr')).toHaveCount(1)
  await page.getByRole('tab', { name: 'Downloads' }).click()
  await expect(page.locator('#panelFetch')).toBeVisible()
  // Problemas primeiro, com a cor de alerta.
  await expect(page.locator('#fetchTable tr').first()).toContainText('fonte-lenta')
  await expect(page.getByText('backoff', { exact: true })).toHaveCSS('color', 'rgb(251, 191, 36)')
  await page.locator('#fetchStatus').selectOption('ok')
  await expect(page.locator('#fetchTable tr')).toHaveCount(1)
  await page.getByRole('button', { name: 'Performance', exact: true }).click()
  await expect(page.locator('#performanceAlerts').getByText('Catálogo em degradação')).toBeVisible()
  await expect(page.locator('#performanceAlerts .alert')).toHaveCSS('color', 'rgb(251, 113, 133)')
})

test('Celular: player antes da lista, tabelas viram cartões e nada estoura a largura', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openDashboard(page, '#canais')
  await expect(page.locator('#libraryCount')).toHaveText('60 de 150 canais')
  const player = await page.locator('#player').boundingBox()
  const search = await page.locator('#search').boundingBox()
  expect(player!.y).toBeLessThan(search!.y)
  await expect(page.locator('[data-section-panel="canais"]')).toHaveCSS('animation-name', 'none')
  for (const hash of ['#visao', '#canais', '#playlists', '#fontes', '#performance', '#historico']) {
    await page.goto(`${baseUrl}/${hash}`)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  await page.goto(`${baseUrl}/#fontes`)
  await expect(page.locator('#rankingTable tr').first().locator('td').nth(1)).toHaveCSS('display', 'block')
  await expect(page.locator('#panelRanking thead')).toHaveCSS('position', 'absolute')
})

test('Larguras intermediárias não comprimem o cabeçalho nem estouram', async ({ page }) => {
  await openDashboard(page)
  for (const width of [360, 480, 768, 942, 1080, 1180, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const heading = await page.getByRole('heading', { level: 1 }).first().boundingBox()
    expect(heading!.width).toBeGreaterThan(260)
    await expect(page.getByRole('button', { name: 'Histórico', exact: true })).toBeAttached()
  }
})

test('Desktop: mpv, Kodi e cópia de link pelo servidor', async ({ page }) => {
  const calls: string[] = []
  await openDashboard(page, '#canais', {
    api: {
      '/api/state': { ok: true, hls_proxy: false, mpv_available: true, backend_mode: 'local' },
      '/api/kodi/status': {
        ok: true,
        kodi: { kodi_binary: '/usr/bin/kodi', pvr_iptvsimple: 'installed', missing_inputstreams: ['inputstream.adaptive'] },
      },
      '/api/kodi/install-inputstreams': () => { calls.push('inputstreams'); return { ok: true, kodi: { status: { pvr_iptvsimple: 'installed' } } } },
      '/api/play': (url: URL) => { calls.push(`play ${url.pathname}`); return { ok: true, mpv: { title: 'Canal 0000' } } },
      '/api/stop': { ok: false, error: 'mpv não responde' },
    },
  })
  await expect(page.locator('#backendPillText')).toHaveText('online · local')
  await page.locator('#entryList .entry').first().click()
  await page.locator('#mpvBtn').click()
  await expect(page.locator('#playerStatus')).toHaveText('Tocando no mpv: Canal 0000.')
  await page.locator('#stopMpvBtn').click()
  await expect(page.locator('#playerStatus')).toHaveText('Falha ao parar o mpv: mpv não responde')

  await expect(page.locator('#kodiPanel')).toBeVisible()
  await expect(page.locator('#kodiBadge')).toHaveText('dependências pendentes')
  await expect(page.locator('#kodiHint')).toHaveText('Falta instalar: inputstream.adaptive.')
  await page.locator('#kodiPanel summary').click()
  await page.locator('#kodiInputstreamsBtn').click()
  await expect(page.locator('#toast')).toHaveText('Kodi acionado.')
  expect(calls).toEqual(['play /api/play', 'inputstreams'])

  // O toast cobre o botão até sumir.
  await expect(page.locator('#toast')).toBeHidden()
  await page.locator('#copyBtn').click()
  await expect(page.locator('#toast')).toHaveText(/URL copiada\.|Não foi possível copiar\./)
})

test('Run sem dados mostra estados vazios em todas as seções', async ({ page }) => {
  await openDashboard(page, '', { online: false, data: { run_id: '' }, chart: false })
  await expect(page.locator('#backendPillText')).toHaveText('servidor offline')
  await expect(page.locator('#healthBadge')).toHaveText('Em formação')
  await expect(page.locator('#stagesTotal')).toHaveText('Sem tempos registrados neste run.')
  await expect(page.locator('#failureList .empty')).toHaveText('Nenhuma falha registrada neste run.')

  await page.locator('[data-section="playlists"]').first().click()
  await expect(page.locator('#playlistNotice')).toContainText('Sem acesso à API de playlists')

  await page.locator('[data-section="fontes"]').first().click()
  await expect(page.locator('[data-section-panel="fontes"] td.muted').first()).toHaveText(/Sem dados|Nenhum/)

  await page.locator('[data-section="historico"]').first().click()
  await expect(page.locator('#historyEmpty')).toContainText('precisam do Chart.js')
})
