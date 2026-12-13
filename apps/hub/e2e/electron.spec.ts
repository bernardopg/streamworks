import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { startMockBackend, type MockBackend } from './mockBackend'

let backend: MockBackend
let profile: string

test.beforeAll(async () => {
  backend = await startMockBackend({ port: 8472 })
  profile = await mkdtemp(join(tmpdir(), 'streamworks-e2e-'))
})

test.afterAll(async () => {
  await backend.close()
  await rm(profile, { recursive: true, force: true })
})

test('Electron reutiliza perfil em dois starts com bridge e IPC íntegros', async ({ browserName: _browserName }, testInfo) => {
  for (let launch = 1; launch <= 2; launch += 1) {
    const messages: string[] = []
    let application: ElectronApplication | undefined
    let page: Page | undefined
    let traceStarted = false
    let failed = false
    try {
      application = await electron.launch({
        args: ['.', `--user-data-dir=${profile}`, '--no-sandbox', '--disable-gpu'],
        env: {
          ...process.env,
          STREAMWORKS_CLOSE_TO_TRAY: '0',
        },
      })
      await application.context().tracing.start({ screenshots: true, snapshots: true, sources: true })
      traceStarted = true
      application.process().stdout?.on('data', chunk => messages.push(chunk.toString()))
      application.process().stderr?.on('data', chunk => messages.push(chunk.toString()))
      page = await application.firstWindow()
      page.on('console', message => messages.push(`[renderer:${message.type()}] ${message.text()}`))

      await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false')
      await expect.poll(() => page?.url()).toBe('http://127.0.0.1:8472/app/')
      const bridge = await page.evaluate(async () => {
        const api = (window as unknown as {
          electron?: {
            controlToken: string
            platform: string
            mpvCheck: () => Promise<{ available: boolean }>
            getServerLogs: () => Promise<unknown[]>
          }
        }).electron
        return {
          tokenLength: api?.controlToken.length ?? 0,
          platform: api?.platform ?? '',
          mpv: await api?.mpvCheck(),
          logsAreArray: Array.isArray(await api?.getServerLogs()),
        }
      })
      expect(bridge.tokenLength).toBeGreaterThanOrEqual(32)
      expect(bridge.platform).toBeTruthy()
      expect(bridge.mpv).toHaveProperty('available')
      expect(bridge.logsAreArray).toBe(true)
      expect(await page.evaluate(() => ({
        hasNodeProcess: typeof (window as unknown as { process?: unknown }).process !== 'undefined',
        hasRequire: typeof (window as unknown as { require?: unknown }).require !== 'undefined',
      }))).toEqual({ hasNodeProcess: false, hasRequire: false })

      await page.evaluate(() => { window.location.href = 'https://example.invalid/blocked' })
      await expect.poll(() => page?.url()).toBe('http://127.0.0.1:8472/app/')
    } catch (error) {
      failed = true
      if (page && !page.isClosed()) {
        await page.screenshot({ path: testInfo.outputPath(`electron-start-${launch}.png`) }).catch(() => undefined)
      }
      if (application && traceStarted) {
        const tracePath = testInfo.outputPath(`electron-start-${launch}-trace.zip`)
        await application.context().tracing.stop({ path: tracePath }).catch(() => undefined)
        traceStarted = false
        await testInfo.attach(`electron-start-${launch}-trace`, {
          path: tracePath,
          contentType: 'application/zip',
        }).catch(() => undefined)
      }
      await testInfo.attach(`electron-start-${launch}.log`, {
        body: Buffer.from(sanitize(messages.join(''))),
        contentType: 'text/plain',
      })
      throw error
    } finally {
      if (application && traceStarted && !failed) {
        await application.context().tracing.stop().catch(() => undefined)
      }
      await application?.close()
    }
  }
})

function sanitize(value: string): string {
  return value
    .replace(/X-IPTV-Control-Token[^\r\n]*/gi, 'X-IPTV-Control-Token=[redacted]')
    .replace(/[A-Za-z0-9_-]{40,}/g, '[redacted]')
}
