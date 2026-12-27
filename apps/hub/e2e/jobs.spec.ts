import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { join } from 'node:path'
import { expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { startRealBackend, type RealBackend } from './realBackend'

// COV-12: uma etapa do pipeline disparada pela tela roda de verdade no
// servidor. O teste confere o estado do job na API e o que ele deixou em
// disco; a origem é local e a raiz é temporária.
let backend: RealBackend

test.describe.configure({ mode: 'serial' })

test.beforeAll(async () => {
  backend = await startRealBackend()
})

test.afterAll(async () => {
  await backend?.close()
})

test.afterEach(async ({ page: _page }, testInfo) => {
  if (testInfo.status !== testInfo.expectedStatus) {
    await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
  }
})

interface Job { running: boolean; preset: string; exitcode: number | null; cancelled: boolean; job_id: string }

const job = async () => (await fetch(`${backend.baseUrl}/api/validate/status`)).json() as Promise<Job>

async function openPipeline(page: Page) {
  await page.goto(`${backend.baseUrl}/app/#/operations/pipeline`)
  await expect(page.getByRole('button', { name: 'Archive' })).toBeEnabled()
}

test('etapa disparada pela tela termina no servidor e deixa o arquivo', async ({ page }) => {
  await openPipeline(page)
  await page.getByRole('button', { name: 'Archive' }).click()
  await expect.poll(job, { timeout: 30_000 }).toMatchObject({ running: false, preset: 'archive', exitcode: 0, cancelled: false })
  await expect(page.getByText(/"archived_to"/)).toBeVisible()
  const archive = join(backend.root, 'playlists', 'archive')
  const [day] = readdirSync(archive)
  expect(readFileSync(join(archive, day, 'functional.m3u'), 'utf8')).toContain('Esporte Um')
})

test('coleta presa numa origem muda continua visível ao recarregar e é cancelada', async ({ page }) => {
  let waiting = 0
  const silent = createServer(() => { waiting += 1 })
  await new Promise<void>(done => silent.listen(0, '127.0.0.1', done))
  const address = silent.address()
  if (!address || typeof address === 'string') throw new Error('origem sem porta')
  const config = (file: string, text: string) => writeFileSync(join(backend.root, 'config', file), text)
  config('sources.txt', `muda|http://127.0.0.1:${address.port}/muda.m3u|country/br/test|origem que não responde\n`)
  config('source_allowlist.txt', '127.0.0.1\n')
  for (const file of ['sources-vod.txt', 'discovery_seeds.txt']) {
    if (existsSync(join(backend.root, 'config', file))) config(file, '')
  }
  try {
    await openPipeline(page)
    await page.getByRole('button', { name: 'Fetch', exact: true }).click()
    await expect.poll(() => waiting, { timeout: 20_000 }).toBe(1)
    const running = await job()
    expect(running).toMatchObject({ running: true, preset: 'fetch', exitcode: null })

    // Quem recarrega a página reencontra o mesmo job, e só um roda por vez.
    await page.reload()
    await expect(page.getByRole('button', { name: 'cancelar' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Archive' })).toBeDisabled()
    await page.getByRole('button', { name: 'cancelar' }).click()
    await expect.poll(job, { timeout: 20_000 }).toMatchObject({ running: false, cancelled: true, job_id: running.job_id })
    expect((await job()).exitcode).not.toBe(0)
    await expect(page.getByRole('button', { name: 'Archive' })).toBeEnabled()
  } finally {
    silent.closeAllConnections()
    await new Promise<void>(done => silent.close(() => done()))
  }
})
