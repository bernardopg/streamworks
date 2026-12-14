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

  // O início não mostra mais o status do backend; o <main> fica ocupado até ele responder.
  await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false')
  expect(backend.stateRequests()).toBeGreaterThanOrEqual(2)
})

test.describe('Celular com toque', () => {
  test.use({ viewport: { width: 360, height: 780 }, isMobile: true, hasTouch: true })

  test('nenhuma tela estoura a largura nem tem alvo de toque menor que 40 px', async ({ page }) => {
    const routes = ['#/hub', '#/live', '#/live/destaque', '#/cinema', '#/playlists', '#/operations', '#/operations/settings', '#/operations/debug', '#/operations/profile']
    await page.goto(`${backend.baseUrl}/app/`)
    await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false')
    for (const route of routes) {
      await page.evaluate(hash => { window.location.hash = hash }, route)
      await page.waitForTimeout(400)
      const found = await page.evaluate(() => {
        const width = window.innerWidth
        // Pseudo-elemento absoluto que amplia a área de toque também conta.
        const hitArea = (element: Element) => {
          const box = element.getBoundingClientRect()
          let [w, h] = [box.width, box.height]
          for (const pseudo of ['::before', '::after']) {
            const style = getComputedStyle(element, pseudo)
            if (style.content === 'none' || style.position !== 'absolute') continue
            const grow = (side: string) => -(parseFloat(side) || 0)
            w = Math.max(w, box.width + grow(style.left) + grow(style.right))
            h = Math.max(h, box.height + grow(style.top) + grow(style.bottom))
          }
          return [w, h]
        }
        const small = [...document.querySelectorAll('button, a[href], [role=button], [role=tab], select')]
          .filter(element => {
            const style = getComputedStyle(element)
            if (style.display === 'none' || style.visibility === 'hidden') return false
            if (element.getBoundingClientRect().width === 0) return false
            const [w, h] = hitArea(element)
            return w < 40 || h < 40
          })
          .map(element => `${element.tagName} "${(element.textContent ?? '').trim().slice(0, 30)}" ${element.getAttribute('aria-label') ?? ''}`)
        return { overflow: document.documentElement.scrollWidth - width, small }
      })
      expect(found.overflow, route).toBeLessThanOrEqual(0)
      expect(found.small, route).toEqual([])
    }
  })
})
