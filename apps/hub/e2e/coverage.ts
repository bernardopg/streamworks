import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test as base } from '@playwright/test'

/**
 * COV-12: com `HUB_E2E_COVERAGE_DIR`, cada teste grava a cobertura V8 do
 * renderer que tocou, e `tools/coverage/coverage_hub_e2e.sh` a converte em
 * LCOV pelos source maps. Sem a variável, é o `test` do Playwright.
 *
 * Só a `page` do teste é medida: contextos abertos à mão e a janela do
 * Electron ficam de fora.
 */
const directory = process.env.HUB_E2E_COVERAGE_DIR

export const test = !directory ? base : base.extend<{ rendererCoverage: void }>({
  rendererCoverage: [async ({ page }, use, testInfo) => {
    await page.coverage.startJSCoverage({ resetOnNavigation: false })
    await use()
    // O teste pode ter fechado a aba; o que ela executou se perde com ela.
    if (page.isClosed()) return
    const entries = (await page.coverage.stopJSCoverage())
      .filter(entry => /\/assets\/[^/]+\.js$/.test(entry.url))
      .map(({ url, functions }) => ({ url, functions }))
    mkdirSync(directory, { recursive: true })
    writeFileSync(join(directory, `${testInfo.testId}-${testInfo.retry}.json`), JSON.stringify(entries))
  }, { auto: true }],
})
