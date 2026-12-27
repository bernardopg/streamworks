import { expect } from '@playwright/test'
import { test } from './coverage'
import { startMockBackend } from './mockBackend'

test('ESPN do Brasil e dos EUA têm cards próprios na mesma categoria', async ({ page }, testInfo) => {
  const backend = await startMockBackend()
  try {
    const groups = ['BR', 'US'].map(country => {
      const variant = {
        id: country, country, title: 'ESPN', url: 'https://example.invalid/' + country,
        group: 'Esportes', source: 'synthetic', quality: 'HD', logo: '', tvg_id: 'espn',
      }
      return {
        key: country === 'BR' ? 'ESPN' : 'ESPN@US', country, display_name: 'ESPN',
        brand: 'ESPN', logo: '', group: 'Esportes', genre: 'sports',
        categories: ['esportes'], quality: 'HD', qualities: ['HD'],
        variant_count: 1, primary: variant, variants: [variant],
      }
    })
    await page.route('**/api/categories*', route => route.fulfill({ json: {
      ok: true, run_id: 'test', categories: [{ slug: 'esportes', title: 'Esportes', count: 2 }],
    } }))
    await page.route('**/api/channel-groups?*', route => route.fulfill({ json: {
      ok: true, total: 2, offset: 0, limit: 40, groups,
    } }))
    await page.goto(backend.baseUrl + '/app/#/live/esportes')
    await expect(page.getByRole('button', { name: /^Assistir ESPN, Brasil/ }).first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Assistir ESPN, Estados Unidos/ }).first()).toBeVisible()
    await expect(page.locator('h2 + span').filter({ hasText: /^2$/ }).first()).toBeVisible()
    for (const width of [1280, 375]) {
      await page.setViewportSize({ width, height: 960 })
      await expect(page.getByRole('button', { name: /^Assistir ESPN, Brasil/ })).toHaveCount(1)
      await expect(page.getByRole('button', { name: /^Assistir ESPN, Estados Unidos/ })).toHaveCount(1)
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
      await page.screenshot({ path: testInfo.outputPath(`editions-${width}.png`), animations: 'disabled' })
    }
    for (const country of ['BR', 'US']) {
      await expect(page.getByText(country, { exact: true }).first()).toBeVisible()
    }
  } finally {
    await backend.close()
  }
})
