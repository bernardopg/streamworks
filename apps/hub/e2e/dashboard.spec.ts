import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, test, type Page } from '@playwright/test'

// Executa os assets reais do dashboard com um catálogo determinístico, sem
// acessar streams, o backend de produção nem dependências externas no CI.
const dashboardDir = resolve(import.meta.dirname, '../../../src/reporting/dashboard')
const baseUrl = 'http://dashboard.test'
const payload = {
  generated_at: '2026-09-30T12:00:00Z',
  library: { label: 'functional.m3u', entries: 520 },
  profiles: Array.from({ length: 40 }, (_, i) => ({
    slug: `perfil-${i}`, title: `Perfil ${i}`, entries: 520,
    description: 'Recorte de teste',
  })),
  entries: Array.from({ length: 520 }, (_, i) => ({
    display: `Canal ${String(i).padStart(4, '0')}`,
    title: `Canal ${String(i).padStart(4, '0')}`,
    url: `https://streams.test/${i}.mp4`, group: 'Esportes', source: 'fonte-teste', host: 'streams.test',
  })),
  ranking: [{ source: 'fonte-teste', valid: 90, invalid: 10, success_rate: 90, score: 90 }],
  fetch: [{ group: 'Brasil', name: 'fonte-teste', status: 'backoff', lines: 520 }],
  history: [{ date: '2026-09-30', generated_at: '2026-09-30T12:00:00Z', valid: 90, success_rate: 90 }],
  performance: {
    status: 'critical', quality_score: 30,
    alerts: [{ level: 'critical', message: 'Catálogo em degradação' }],
  },
}

async function openDashboard(page: Page, hash = '') {
  const replacements: Record<string, string> = {
    STYLES_HREF: '/styles.css', APP_HREF: '/app.js',
    WORKSPACE: '/workspace', GENERATED_AT: payload.generated_at,
    LIBRARY_LABEL: 'functional.m3u', LIBRARY_PATH: '/workspace/playlists/current/functional.m3u',
    LIBRARY_ENTRIES: '520', PROFILES_TOTAL: '40', METRIC_SOURCES: '1',
    METRIC_MERGED: '520', METRIC_VALIDATED: '90', METRIC_SUCCESS: '90',
    PAYLOAD_B64: Buffer.from(JSON.stringify(payload)).toString('base64'),
  }
  const template = readFileSync(resolve(dashboardDir, 'index.html'), 'utf8')
  // O template publicado carrega cada script de CDN com versão fixa e SRI.
  const cdnScripts = template.match(/<script\s[^>]*src="https:\/\/[^"]+"[^>]*>/g) ?? []
  expect(cdnScripts.length).toBeGreaterThan(0)
  for (const tag of cdnScripts) {
    expect(tag).toMatch(/integrity="sha384-[A-Za-z0-9+/=]+"/)
    expect(tag).not.toContain('@latest')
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
    if (url.origin === baseUrl) {
      if (url.pathname === '/') return route.fulfill({ contentType: 'text/html', body: html })
      if (url.pathname === '/app.js' || url.pathname === '/styles.css') {
        return route.fulfill({
          contentType: url.pathname.endsWith('.js') ? 'text/javascript' : 'text/css',
          body: readFileSync(resolve(dashboardDir, url.pathname.slice(1)), 'utf8'),
        })
      }
    }
    // Dublê do contrato de Chart.js: registra o resize feito após revelar os
    // canvases. O desenho real é conferido também na validação visual local.
    if (url.hostname === 'cdn.jsdelivr.net' && url.pathname.includes('chart.js')) {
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
  await expect(page.locator('#libraryCount')).toContainText('520 de 520')
}

async function expectSection(page: Page, name: string) {
  await expect(page.locator(`[data-section-panel="${name}"]`)).toBeVisible()
  await expect(page.locator('.section-link[aria-current="page"]')).toHaveAttribute('data-section', name)
  await expect(page.locator('[data-section-panel]:visible')).toHaveCount(1)
}

test('Dashboard preserva navegação, Voltar/Avançar e deep links', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await openDashboard(page)
  await expectSection(page, 'controle')
  await page.getByRole('button', { name: 'Fontes', exact: true }).click()
  await expectSection(page, 'fontes')
  await page.getByRole('button', { name: 'Histórico', exact: true }).click()
  await expectSection(page, 'historico')
  await page.goBack()
  await expectSection(page, 'fontes')
  await page.goBack()
  await expectSection(page, 'controle')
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
  expect(errors).toEqual([])
})

test('Dashboard limita atalhos de playback ao Controle e restaura a busca', async ({ page }) => {
  await openDashboard(page, '#fontes')
  const selection = await page.locator('#selectionMetric').textContent()
  await page.locator('h1').filter({ hasText: 'Fontes' }).click()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(page.locator('#selectionMetric')).toHaveText(selection!)
  await expect(page.locator('#player')).not.toHaveAttribute('data-play-calls')
  await page.keyboard.press('/')
  await expectSection(page, 'controle')
  await expect(page.locator('#search')).toBeFocused()
  await page.locator('#search').fill('Canal 0050')
  await expect(page.locator('#entryList .entry')).toHaveCount(1)
  await page.locator('#search').fill('não existe')
  await expect(page.getByText('Nenhum resultado para o recorte atual.', { exact: true }).first()).toBeVisible()
})

test('Dashboard preserva scroll na seleção e paginação, e esconde controles inativos', async ({ page }) => {
  await openDashboard(page)
  await expect(page.locator('#batchToolbar')).toBeHidden()
  await expect(page.locator('#playerLoading')).toBeHidden()
  const row = page.locator('#entryList .entry').nth(80)
  await row.scrollIntoViewIfNeeded()
  const before = await page.locator('#entryList').evaluate(el => el.scrollTop)
  expect(before).toBeGreaterThan(0)
  await row.click()
  await expect(page.locator('#selectionMetric')).toHaveText('Canal 0080')
  expect(await page.locator('#entryList').evaluate(el => el.scrollTop)).toBe(before)
  await page.locator('#loadMoreBtn').click()
  await expect(page.locator('#entryList .entry')).toHaveCount(520)
  expect(await page.locator('#entryList').evaluate(el => el.scrollTop)).toBe(before)
  await expect(page.locator('#loadMoreBtn')).toBeHidden()
  await page.locator('#entryList .entry-checkbox').nth(80).check()
  await expect(page.locator('#batchToolbar')).toBeVisible()
  await expect(page.locator('#batchCount')).toHaveText('1 selecionado')
  await page.locator('#batchClear').click()
  await expect(page.locator('#batchToolbar')).toBeHidden()
  await page.locator('#search').fill('Canal 0050')
  await expect(page.locator('#entryList .entry')).toHaveCount(1)
  expect(await page.locator('#entryList').evaluate(el => el.scrollTop)).toBe(0)
})

test('Dashboard conserva cores semânticas de qualidade e alertas', async ({ page }) => {
  await openDashboard(page, '#fontes')
  await expect(page.getByText('90.0%', { exact: true })).toHaveCSS('color', 'rgb(52, 211, 153)')
  await expect(page.getByText('backoff', { exact: true })).toHaveCSS('color', 'rgb(251, 191, 36)')
  await page.getByRole('button', { name: 'Performance', exact: true }).click()
  await expect(page.getByText('Catálogo em degradação', { exact: true })).toHaveCSS('color', 'rgb(251, 113, 133)')
})

test('Dashboard móvel prioriza player, mantém anchors e evita overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openDashboard(page)
  const player = await page.locator('#player').boundingBox()
  const search = await page.locator('#search').boundingBox()
  expect(player!.y).toBeLessThan(search!.y)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await expect(page.locator('[data-section-panel="controle"]')).toHaveCSS('animation-name', 'none')
  await page.getByRole('button', { name: 'Histórico', exact: true }).click()
  await page.getByRole('link', { name: 'Lista', exact: true }).click()
  await expectSection(page, 'controle')
  await expect(page).toHaveURL(`${baseUrl}/#library`)
  await expect(page.locator('#library')).toBeInViewport()
  await page.getByRole('link', { name: 'Buscar', exact: true }).click()
  await expect(page.locator('#search')).toBeInViewport()
})

test('Dashboard se adapta a tamanhos intermediários sem comprimir o cabeçalho', async ({ page }) => {
  await openDashboard(page)
  for (const width of [360, 480, 768, 942, 1180, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const heading = await page.getByRole('heading', { level: 1 }).first().boundingBox()
    expect(heading!.width).toBeGreaterThan(280)
    if (width <= 1180) await expect(page.getByRole('link', { name: 'Buscar', exact: true })).toBeVisible()
    else await expect(page.getByRole('link', { name: 'Buscar', exact: true })).toBeHidden()
  }
})
