import { spawnSync } from 'node:child_process'
import { mkdtemp, rm, stat } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { _electron, expect, type ElectronApplication, type Page } from '@playwright/test'
import { test } from './coverage'
import { publishMovie, startRealBackend } from './realBackend'

// A saída fragmentada do Electron não é seekable. No HLS EVENT do navegador,
// apenas a parte já convertida está disponível. Observe a posição do filme e
// os quadros decodificados, pois o relógio local pode recomeçar em zero.
async function playingAt(page: Page, target: number) {
  await expect.poll(() => page.evaluate(t => {
    const slider = document.querySelector('[aria-label="Posição do vídeo"]')
    const position = Number(slider?.getAttribute('aria-valuenow'))
    const video = document.querySelector('video') as (HTMLVideoElement & { webkitAudioDecodedByteCount: number }) | null
    return Boolean(video && !video.error && !video.paused && !video.seeking &&
      video.videoWidth > 0 && video.getVideoPlaybackQuality().totalVideoFrames > 2 &&
      video.webkitAudioDecodedByteCount > 0 && position >= t + 1 && position <= t + 5)
  }, target), { timeout: 20000 }).toBe(true)
}

for (const { desktop, hevc } of [
  { desktop: false, hevc: false },
  { desktop: true, hevc: false },
  { desktop: true, hevc: true },
]) {
  test(`Cinema ${desktop ? 'Electron' : 'web'} avança, volta e retoma ${hevc ? 'HEVC' : 'MKV com AC-3'}`, async ({ page }) => {
    test.setTimeout(90000)
    const file = hevc ? 'seek.mp4' : 'seek.mkv'
    const backend = await startRealBackend({
      port: desktop ? 8472 : undefined,
      channels: [{ name: 'Filme Clássico', id: 'qa', group: 'Filmes', path: '/movie/' + file }],
    })
    let app: ElectronApplication | undefined
    const profile = await mkdtemp(join(tmpdir(), 'hub-seek-'))
    try {
      test.skip(!backend.mediaAvailable, 'sem FFmpeg para gerar a mídia')
      const dir = join(backend.root, 'media', 'movie')
      if (hevc) {
        const encoders = spawnSync('ffmpeg', ['-encoders'], { encoding: 'utf8' })
        test.skip(!encoders.stdout.includes('libx265'), 'FFmpeg sem libx265')
      }
      const result = spawnSync('ffmpeg', [
        '-v', 'error', '-nostdin', '-stream_loop', '19', '-i', join(dir, 'clip.mp4'),
        '-t', '120', ...(hevc
          ? ['-c:v', 'libx265', '-preset', 'ultrafast', '-x265-params', 'pools=2', '-c:a', 'copy']
          : ['-c:v', 'copy', '-c:a', 'ac3']), join(dir, file),
      ], { encoding: 'utf8' })
      expect(result.status, result.stderr).toBe(0)
      publishMovie(backend, file)
      if (desktop) {
        app = await _electron.launch({
          args: ['.', '--user-data-dir=' + profile, '--no-sandbox'],
          env: { ...process.env, STREAMWORKS_CLOSE_TO_TRAY: '0' },
        })
        page = await app.firstWindow()
        await page.waitForURL(backend.baseUrl + '/app/')
        await page.evaluate(() => { location.hash = '#/cinema' })
      } else {
        await page.goto(backend.baseUrl + '/app/#/cinema')
      }
      const card = page.getByRole('button', { name: /Filme Clássico/ }).first()
      await card.click()
      await page.getByRole('dialog').getByRole('button', { name: /^Assistir/ }).click()
      await playingAt(page, 0)
      // Abrir de novo sem progresso salvo exercita o cache de mídia do
      // Chromium. Uma conversão nova não pode herdar os pacotes da anterior.
      await page.mouse.move(400, 300)
      await page.getByLabel('Fechar player', { exact: true }).click()
      await page.evaluate(() => { location.hash = '#/live/__history__' })
      await page.getByRole('button', { name: 'Assistir Filme Clássico, Brasil', exact: true }).first().click()
      await playingAt(page, 0)
      const slider = page.getByRole('slider', { name: 'Posição do vídeo' })
      await expect(slider).toHaveAttribute('aria-valuemax', '120')
      for (const target of [17, 5, 42]) {
        await page.mouse.move(400, 300)
        await slider.hover()
        const box = await slider.boundingBox()
        if (!box) throw new Error('controle de posição ausente')
        await slider.click({ position: { x: box.width * target / 120, y: box.height / 2 } })
        await playingAt(page, target)
      }
      await page.evaluate(() => document.querySelector('video')?.pause())
      await page.mouse.move(400, 300)
      await page.getByLabel('Fechar player', { exact: true }).click()
      await expect(page.locator('video')).toHaveCount(0)
      await page.evaluate(() => { location.hash = '#/cinema' })
      const before = backend.originRanges().length
      await card.click()
      await playingAt(page, 42)
      // Com +ignidx o FFmpeg chega ao ponto lendo o arquivo desde o início.
      // A retomada deve buscar perto de 42/120, além de consultar o índice.
      const { size } = await stat(join(dir, file))
      const offsets = backend.originRanges().slice(before)
      if (!hevc) expect(offsets.some(offset => offset > size * 0.2 && offset < size * 0.5), JSON.stringify(offsets)).toBe(true)
    } finally {
      await app?.close()
      await backend.close()
      await rm(profile, { recursive: true, force: true })
    }
  })
}
