import { spawnSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { expect } from '@playwright/test'
import { test } from './coverage'
import { startRealBackend } from './realBackend'

// Uma resposta HTTP 200 e o avanço do relógio não bastam. O Chromium
// consegue tocar apenas uma das trilhas sem emitir erro de mídia.
for (const { name, file, args, audioOnly, engine } of [
  { name: 'Esporte DASH', file: 'dash/test.mpd', args: ['-codec', 'copy', '-f', 'dash'], audioOnly: false, engine: 'dash' },
  { name: 'Esporte HLS', file: 'hls/test.m3u8', args: ['-codec', 'copy', '-f', 'hls'], audioOnly: false, engine: 'hls' },
  { name: 'Rádio MP3', file: 'radio.mp3', args: ['-vn', '-c:a', 'libmp3lame'], audioOnly: true },
  { name: 'Matroska AC3', file: 'filme.mkv', args: ['-c:v', 'copy', '-c:a', 'ac3'], audioOnly: false },
]) {
  test(`${name} decodifica as trilhas esperadas com o servidor real`, async ({ page }) => {
    const channel = { id: 'qa', name, group: 'Esportes', path: '/' + file }
    const backend = await startRealBackend({ channels: [channel] })
    try {
      test.skip(!backend.mediaAvailable, 'sem FFmpeg para gerar a mídia')
      const media = join(backend.root, 'media')
      const engines: string[] = []
      if (engine) {
        mkdirSync(join(media, engine), { recursive: true })
        // A origem sintética permite que os motores leiam os segmentos via MSE.
        await page.route(backend.originUrl + '/**', async route => {
          const response = await route.fetch()
          await route.fulfill({ response, headers: { ...response.headers(), 'access-control-allow-origin': '*' } })
        })
        page.on('response', response => {
          const id = new URL(response.url()).pathname.match(/\/assets\/(dash|hls)-[a-f0-9]+\.js$/)?.[1]
          if (id && response.ok()) engines.push(id)
        })
      }
      const result = spawnSync('ffmpeg', [
        '-v', 'error', '-nostdin', '-i', join(media, 'movie', 'clip.mp4'), ...args, join(media, file),
      ], { encoding: 'utf8' })
      expect(result.status, result.stderr).toBe(0)
      // O classificador pode separar rádio e filmes da categoria de TV.
      // O histórico abre a mesma fonte sem depender dessa classificação.
      await page.addInitScript(item => {
        localStorage.setItem('iptv_library_v2', JSON.stringify({
          updatedAt: Date.now(), favorites: [], vodProgress: {}, history: [item],
        }))
      }, { title: name, id: channel.id, group: channel.group, url: backend.originUrl + channel.path,
        source: 'qa', logo: '', quality: 'HD', tvg_id: channel.id })
      await page.goto(backend.baseUrl + '/app/#/live/__history__')
      const play = page.getByRole('button', { name: 'Assistir ' + name, exact: true }).first()
      await expect(play).toBeVisible()
      expect(engines).toEqual([])
      await play.click()
      await expect.poll(() => page.evaluate(() => {
        const video = document.querySelector('video') as (HTMLVideoElement & { webkitAudioDecodedByteCount: number }) | null
        if (!video || video.paused || video.currentTime < 0.5) return null
        return {
          audio: video.webkitAudioDecodedByteCount > 0,
          picture: video.videoWidth > 0 && video.getVideoPlaybackQuality().totalVideoFrames > 1,
          error: video.error?.code ?? null,
        }
      }), { timeout: 20000 }).toEqual({ audio: true, picture: !audioOnly, error: null })
      if (engine) expect(engines).toContain(engine)
    } finally {
      await backend.close()
    }
  })
}
