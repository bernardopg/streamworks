import { readFileSync } from 'node:fs'
import { expect } from '@playwright/test'
import { test } from './coverage'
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
    const routes = ['#/hub', '#/live', '#/live/destaque', '#/guide', '#/live/esportes', '#/live/radio', '#/live/infantil', '#/list', '#/resume', '#/admin', '#/addons', '#/live/__favorites__', '#/live/__history__', '#/cinema', '#/playlists', '#/operations', '#/operations/settings', '#/operations/debug', '#/operations/profile']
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

test.describe('Área segura do iPhone XS', () => {
  test.use({ viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true })

  test('o rodapé reserva a área de gesto uma vez, sem cobrir o Cinema', async ({ page }) => {
    await page.goto(`${backend.baseUrl}/app/#/cinema`)
    await page.addStyleTag({ content: ':root { --safe-top: 44px; --safe-bottom: 34px; }' })
    const nav = page.getByRole('navigation', { name: 'Navegação principal' })
    await expect(nav).toBeVisible()
    const buttons = nav.getByRole('button')
    await expect(buttons).toHaveCount(5)
    const main = await page.getByRole('main').boundingBox()
    const bar = await nav.boundingBox()
    expect(bar?.height).toBe(48 + 34)
    expect(bar?.y).toBe(812 - 82)
    expect((main?.y ?? 0) + (main?.height ?? 0)).toBe(bar?.y)
    for (const button of await buttons.all()) await expect(button).toHaveCSS('height', '48px')
  })
})

test('Perfil personaliza o início e os atalhos, sem perder o acesso ao Menu', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto(`${backend.baseUrl}/app/#/operations/profile`)
  await page.getByText('Personalizar navegação').click()
  await page.getByLabel('Atalho 2').selectOption('radio')
  await page.getByLabel('Página inicial').first().selectOption('__list__')
  await page.goto(`${backend.baseUrl}/app/?reload=1`)
  await expect(page.getByText('Abra o Cinema para salvar um título')).toBeVisible()
  const bar = page.getByRole('navigation', { name: 'Navegação principal' })
  await bar.getByText('Rádio').click()
  await expect(page).toHaveURL(/#\/live\/radio$/)
  await bar.getByText('Menu').click()
  await page.getByText('Retomar', { exact: true }).first().click()
  await expect(page.getByText('Nenhum título em andamento.')).toBeVisible()
  await bar.getByText('Menu').click()
  await page.getByRole('button', { name: 'Perfil', exact: true }).click()
  await page.getByText('Personalizar navegação').click()
  await page.getByText('Restaurar navegação padrão').click()
  await expect(bar.getByText('Ao vivo')).toBeVisible()
})

test('Administração identifica a versão instalada do Hub', async ({ page }) => {
  const { version } = JSON.parse(readFileSync('package.json', 'utf8'))
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto(backend.baseUrl + '/app/#/admin')
  await expect(page.getByRole('heading', { name: 'Administração' })).toBeVisible()
  await expect(page.getByText('StreamWorks ' + version, { exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375)
})
