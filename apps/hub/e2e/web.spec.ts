import { expect, test } from '@playwright/test'
import { startMockBackend, type MockBackend } from './mockBackend'

let backend: MockBackend

test.beforeAll(async () => {
  backend = await startMockBackend({ startingFailures: 1 })
})

test.afterAll(async () => {
  await backend.close()
})

test('Web recupera de starting e chega à tela principal pronta', async ({ page }) => {
  await page.goto(`${backend.baseUrl}/app/`)

  await expect(page.getByText('Backend iniciando')).toBeVisible()
  await expect(page.getByText('Backend pronto')).toBeVisible()
  await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false')
  expect(backend.stateRequests()).toBeGreaterThanOrEqual(2)
})
