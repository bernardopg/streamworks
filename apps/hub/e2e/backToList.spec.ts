import { expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { startRealBackend, type RealBackend } from './realBackend'

// COV-14, fluxo 6 do roteiro (docs/platforms/device-flows.md): fechar o player
// devolve à mesma lista, na mesma posição. No celular quem fecha é o "voltar".
let backend: RealBackend

const SYLLABLES = ['ba', 'ce', 'di', 'fo', 'gu', 'la', 'me', 'ni', 'po', 'ru', 'sa', 'te']
const names = SYLLABLES.flatMap(a => SYLLABLES.map(b => `Arena ${a}${b}lo ${b}${a}ra`))

const scrollTop = (page: Page) => page.evaluate(() => document.querySelector('main')?.scrollTop ?? 0)

async function closePlayer(page: Page, phone: boolean) {
  if (phone) await page.goBack()
  else await page.keyboard.press('Escape')
  await expect(page.locator('video')).toHaveCount(0)
}

test.beforeAll(async () => {
  backend = await startRealBackend({ indexedCatalog: names, snapshots: ['e2e'], currentRunId: 'e2e' })
})

test.afterAll(async () => {
  await backend?.close()
})

for (const [device, viewport] of [['computador', { width: 1280, height: 800 }], ['celular em pé', { width: 390, height: 844 }]] as const) {
  test.describe(device, () => {
    const phone = device !== 'computador'
    test.use({ viewport, hasTouch: phone, isMobile: phone })

    test('fechar o canal volta para o mesmo card, no mesmo lugar', async ({ page }) => {
      test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar mídia')
      await page.goto(`${backend.baseUrl}/app/#/live/esportes`)
      const cards = page.getByRole('button', { name: /^Assistir Arena/ })
      const last = page.getByRole('button', { name: new RegExp(`^Assistir ${names.at(-1)}`) })
      await expect(cards.first()).toBeVisible()
      // A lista chega em páginas; rolar até o fim pede as próximas.
      await expect(async () => {
        await cards.last().scrollIntoViewIfNeeded()
        await expect(last).toBeInViewport({ timeout: 500 })
      }).toPass({ timeout: 30_000 })
      const loaded = await cards.count()
      const middle = cards.nth(Math.floor(loaded * 0.6))
      await middle.scrollIntoViewIfNeeded()
      const name = await middle.getAttribute('aria-label')
      const before = await scrollTop(page)
      expect(before).toBeGreaterThan(500)

      await middle.click()
      await expect.poll(() => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0), { timeout: 20_000 }).toBeGreaterThan(0.5)
      await closePlayer(page, phone)

      await expect(page).toHaveURL(/#\/live\/esportes$/)
      expect(await cards.count()).toBe(loaded)
      expect(await cards.nth(Math.floor(loaded * 0.6)).getAttribute('aria-label')).toBe(name)
      expect(await scrollTop(page)).toBe(before)
    })

    test('voltar com a busca aberta fecha a busca e mantém a página', async ({ page }) => {
      await page.goto(`${backend.baseUrl}/app/#/hub`)
      await page.evaluate(() => { location.hash = '#/live/esportes' })
      await expect(page.getByRole('button', { name: /^Assistir Arena/ }).first()).toBeVisible()
      await page.getByRole('button', { name: /^Buscar/ }).filter({ visible: true }).first().click()
      const field = page.getByLabel('Buscar por canal, filme ou série')
      await expect(field).toBeVisible()
      await page.goBack()
      await expect(field).toHaveCount(0)
      await expect(page).toHaveURL(/#\/live\/esportes$/)
      await page.goBack()
      await expect(page).toHaveURL(/#\/hub$/)
    })
  })
}
