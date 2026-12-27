import { expect } from '@playwright/test'
import { test } from './coverage'
import { startMockBackend } from './mockBackend'

const at = '2026-12-21T14:05:00Z'
const items = ['arena-sul', 'cultura-local', 'noticias-norte'].map((name, line) => ({
  name, id: name, line, group: 'country/br', state: 'active', url: 'https://example.invalid/list.m3u',
  stats: { success_rate: 98 - line * 4 },
}))

for (const width of [1440, 820, 390]) {
  test(`Configurações sem rolagem horizontal a ${width}px`, async ({ page }, testInfo) => {
    const backend = await startMockBackend()
    try {
      await page.setViewportSize({ width, height: 940 })
      await page.route('**/api/config-items?*', route => route.fulfill({ json: route.request().url().includes('audit=1')
        ? { ok: true, changes: items.map(({ id }) => ({ id, at, actor: 'operador', action: 'state', before: { state: 'quarantine' }, after: { state: 'active' } })) }
        : { ok: true, kind: 'sources', file: 'sources.txt', states: ['active', 'quarantine', 'disabled'], counts: { active: 3 }, total: 3, items } }))
      await page.route('**/api/runtime-settings', route => route.fulfill({ json: {
        ok: true, version: 'v2', run_version: 'v1', updated_at: at, base: {}, values: {},
        settings: [{ key: 'IPTV_PRESET_WORKERS', label: 'Validações simultâneas', group: 'Validação', kind: 'int', default: '8', apply: 'next_run', consumers: ['pipeline'] }],
      } }))
      await page.route('**/api/secrets', route => route.fulfill({ json: {
        ok: true, secrets: [
          { key: 'TEST_BOT', label: 'Avisos do bot', help: 'Envia avisos de conclusão.', defined: true, source: 'ui', updated_at: at, revocable: true, apply: 'restart' },
          { key: 'TEST_CATALOG', label: 'Catálogo', help: 'Consulta de metadados.', defined: false, source: '', revocable: false, apply: 'immediate' },
        ],
      } }))
      await page.goto(backend.baseUrl + '/app/#/operations/settings')
      const settings = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Configurações', exact: true }) }).last()
      async function check(name: string) {
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBe(0)
        expect(await settings.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0)
        await page.screenshot({ path: testInfo.outputPath(`${name}-${width}.png`), animations: 'disabled' })
      }
      await settings.getByText('Segredos', { exact: true }).click()
      await settings.getByText('Trocar', { exact: true }).click()
      await expect(settings.locator('input[type=password]')).toHaveValue('')
      await check('segredos')
      await settings.getByRole('button', { name: 'Fontes', exact: true }).click()
      await settings.getByLabel('Selecionar página').check()
      await expect(settings.getByText('Apagar seleção')).toBeVisible()
      await check('lote')
      await settings.getByRole('button', { name: 'Histórico', exact: true }).click()
      await expect(settings.getByText('Ativa', { exact: true })).toHaveCount(3)
      await check('historico')
    } finally {
      await backend.close()
    }
  })
}
