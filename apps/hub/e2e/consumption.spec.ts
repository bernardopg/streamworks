import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { gzipSync } from 'node:zlib'
import { expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { startRealBackend, type RealBackend } from './realBackend'

// COV-12: o que o uso da tela deixa no servidor real, além do que ela mostra:
// eventos de reprodução (AUD-19, PIPE-08), guia por canal e favoritos.
const RUN = '11111111-2222-4333-8444-555555555555'
let backend: RealBackend

test.describe.configure({ mode: 'serial' })

test.beforeAll(async () => {
  backend = await startRealBackend({ snapshots: [RUN], currentRunId: RUN })
})

test.afterAll(async () => {
  await backend?.close()
})

test.afterEach(async ({ page: _page }, testInfo) => {
  if (testInfo.status !== testInfo.expectedStatus) {
    await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
  }
})

async function openSports(page: Page) {
  await page.goto(`${backend.baseUrl}/app/#/live/esportes`)
  await expect(page.getByRole('button', { name: /Assistir Esporte Um/ })).toBeVisible()
}

async function watch(page: Page, seconds: number) {
  await page.getByRole('button', { name: /Assistir Esporte Um/ }).click()
  await expect.poll(
    () => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0),
    { timeout: 20_000 },
  ).toBeGreaterThan(seconds)
}

interface Stats {
  started: number
  failed: number
  sessions?: { n: number; watched_ms: number; stalls: number; switches: number }
}

function liveStats(): Stats | null {
  const raw = backend.readRootFile(`data/playback-stats/live-${RUN}.json`)
  return raw ? JSON.parse(raw) as Stats : null
}

test('assistir e fechar vira abertura e sessão no run publicado', async ({ page }) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  await openSports(page)
  await watch(page, 1.5)
  await page.getByLabel('Fechar player').click()
  await expect.poll(() => liveStats()?.sessions?.n, { timeout: 15_000 }).toBe(1)
  const stats = liveStats()!
  expect(stats).toMatchObject({ started: 1, failed: 0, sessions: { switches: 0 } })
  expect(stats.sessions!.watched_ms).toBeGreaterThanOrEqual(1_000)
  // Nem endereço nem nome do canal saem do aparelho.
  const raw = backend.readRootFile(`data/playback-stats/live-${RUN}.json`)!
  expect(raw).not.toContain('Esporte')
  expect(raw).not.toContain('127.0.0.1')
})

test('fechar a aba com o vídeo aberto também entrega a sessão', async ({ page }) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  const before = liveStats()
  await openSports(page)
  await watch(page, 1.5)
  // Aba fechada de verdade: o que ficasse na fila do navegador só sairia na
  // próxima visita, e este contexto não faz outra.
  await page.close({ runBeforeUnload: true })
  await expect.poll(() => liveStats()?.sessions?.n, { timeout: 15_000 }).toBe((before?.sessions?.n ?? 0) + 1)
  expect(liveStats()!.started).toBe((before?.started ?? 0) + 1)
})

test('o card mostra o programa que o guia pronto diz estar no ar', async ({ page }) => {
  const now = Math.floor(Date.now() / 1000)
  const directory = join(backend.root, 'data', 'guide')
  mkdirSync(directory, { recursive: true })
  writeFileSync(join(directory, 'index.json.gz'), gzipSync(JSON.stringify({
    schema: 'streamworks-guide/v1', built_at: now, errors: [], aliases: {},
    programmes: { 'esporte-um.br': [
      [now - 1800, now + 1800, 'Mesa Redonda', ''],
      [now + 1800, now + 5400, 'Compacto da Rodada', ''],
    ] },
  })))
  await openSports(page)
  await expect(page.getByTitle('Agora: Mesa Redonda')).toBeVisible()
  await expect(page.getByTitle('Agora: Compacto da Rodada')).toHaveCount(0)
})

test('favorito é gravado no servidor e aparece em outro aparelho', async ({ page, browser }) => {
  await openSports(page)
  const saved = page.waitForResponse(response =>
    response.url().endsWith('/api/preferences') && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Adicionar favorito' }).first().click()
  expect((await saved).ok()).toBe(true)

  // Contexto novo: sem o localStorage da primeira página.
  const other = await browser.newContext()
  try {
    const phone = await other.newPage()
    await openSports(phone)
    await expect(phone.getByRole('button', { name: 'Remover favorito' }).first()).toBeVisible()
  } finally {
    await other.close()
  }
})
