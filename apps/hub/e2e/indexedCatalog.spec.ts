import { _electron as electron, expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { startRealBackend, type RealBackend } from './realBackend'

let backend: RealBackend
test.beforeAll(async () => {
  backend = await startRealBackend({ port: 8472, indexedCatalog: true, snapshots: ['e2e'], currentRunId: 'e2e' })
})
test.afterAll(async () => { await backend?.close() })

async function checkCatalog(page: Page) {
  await page.evaluate(() => { window.location.hash = '#/live/esportes' })
  const grid = page.getByRole('region', { name: 'Esportes', exact: true })
  const cards = grid.locator('[aria-label^="Assistir Arena"]')
  async function checkCards(count: number) {
    await expect(cards).toHaveCount(count)
    await expect(grid.locator('h2 + span')).toHaveText(String(await cards.count()))
    for (const card of await cards.all()) {
      await card.scrollIntoViewIfNeeded()
      const image = card.locator('img[src*="logo-proxy"]')
      await expect(image).toBeVisible()
      await expect.poll(() => image.evaluate((node: HTMLImageElement) => node.naturalWidth)).toBe(32)
    }
  }
  await checkCards(2)
  await expect(grid.locator('section h3')).toHaveText(['Brasil', 'Argentina'])
  await expect(page.locator('button[title="Esportes"] [aria-label="2 canais"]').first()).toBeAttached()
  async function filter(label: string, option: string) {
    await grid.getByRole('button', { name: new RegExp('^' + label) }).click()
    await page.getByRole('listbox', { name: label }).getByRole('option', { name: option, exact: true }).click()
  }
  await filter('Saúde', 'Todas')
  await checkCards(3)
  await expect(grid.getByRole('button', { name: /Assistir Arena Reserva/ })).toBeVisible()
  await filter('Classificação', '+18')
  await checkCards(1)
  await expect(grid.getByRole('button', { name: /Assistir Arena Restrita/ })).toBeVisible()
  await grid.getByLabel('Limpar filtro Classificação').click()
  await checkCards(3)
  const br = grid.getByRole('region', { name: 'Brasil' })
  const touch = await page.evaluate(() => matchMedia('(hover: none)').matches)
  if (!touch) await br.getByRole('button', { name: /Assistir Arena Brasil/ }).hover()
  await br.getByLabel(touch ? '2 fontes de Arena Brasil' : 'Escolher fonte de Arena Brasil').click()
  const sources = page.getByRole('menu', { name: 'Fontes de Arena Brasil' }).getByRole('menuitem')
  await expect(sources).toHaveCount(2)
  await sources.nth(1).click()
  const player = page.getByRole('dialog', { name: 'Player — Arena Brasil', exact: true })
  await expect(player).toBeVisible()
  await expect(player.getByText('Arena Brasil', { exact: true }).filter({ visible: true }).first()).toBeVisible()
}

for (const width of [1440, 390]) {
  test.describe(`Catálogo a ${width}px`, () => {
    test.use({ locale: 'pt-BR', viewport: { width, height: 900 }, hasTouch: width === 390, isMobile: width === 390 })
    test('índice no navegador', async ({ page }) => {
      await page.goto(backend.baseUrl + '/app/')
      await checkCatalog(page)
    })
  })
}

test('índice no Electron', async () => {
  const app = await electron.launch({
    args: ['.', `--user-data-dir=${backend.root}/electron`, '--no-sandbox', '--lang=pt-BR'],
    env: { ...process.env, STREAMWORKS_CLOSE_TO_TRAY: '0', LANGUAGE: 'pt_BR' },
  })
  try {
    const page = await app.firstWindow()
    await expect(page).toHaveURL(backend.baseUrl + '/app/')
    await checkCatalog(page)
  } finally {
    await app.close()
  }
})
