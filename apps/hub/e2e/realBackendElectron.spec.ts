import { _electron as electron, expect, test, type ElectronApplication } from '@playwright/test'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { startRealBackend, type RealBackend } from './realBackend'

// COV-12: o app Electron reaproveita o control_room_server.py real na 8472 e
// toca pelo caminho próprio do desktop (protocolo iptv:// no processo main),
// que o navegador não exercita.
let backend: RealBackend
let profile: string

test.beforeAll(async () => {
  backend = await startRealBackend({ port: 8472 })
  profile = await mkdtemp(join(tmpdir(), 'streamworks-e2e-electron-'))
})

test.afterAll(async () => {
  await backend?.close()
  await rm(profile, { recursive: true, force: true })
})

test('Electron com backend real abre o catálogo e toca o canal HLS', async ({ browserName: _browserName }, testInfo) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  const messages: string[] = []
  let application: ElectronApplication | undefined
  try {
    application = await electron.launch({
      args: ['.', `--user-data-dir=${profile}`, '--no-sandbox'],
      env: { ...process.env, STREAMWORKS_CLOSE_TO_TRAY: '0' },
    })
    application.process().stdout?.on('data', chunk => messages.push(String(chunk)))
    application.process().stderr?.on('data', chunk => messages.push(String(chunk)))
    const page = await application.firstWindow()
    await expect.poll(() => page.url(), { timeout: 30_000 }).toBe('http://127.0.0.1:8472/app/')
    await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false')

    await page.evaluate(() => { window.location.hash = '#/live/esportes' })
    await page.getByRole('button', { name: /Assistir Esporte Um/ }).click()
    await expect.poll(
      () => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0),
      { timeout: 25_000 },
    ).toBeGreaterThan(0.5)
    const requests = backend.originRequests()
    expect(requests).toContain('GET /live/index.m3u8')
    expect(requests.some(line => /^GET \/live\/seg\d+\.ts$/.test(line))).toBe(true)
  } catch (error) {
    await testInfo.attach('electron.log', { body: messages.join(''), contentType: 'text/plain' })
    await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
    throw error
  } finally {
    await application?.close()
  }
})
