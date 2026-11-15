import { _electron as electron, expect, test } from '@playwright/test'
import { createServer, type Server } from 'node:http'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { execFileSync } from 'node:child_process'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { startMockBackend, type MockBackend } from './mockBackend'

// Prova com net.request/net.fetch reais; um 200 de um mock IPC não comprova
// que Chromium aceitou Referer/User-Agent/Cookie e encaminhou Range.
test('Electron preserva headers por item em probe, HLS, Range e fallbacks', async () => {
  let backend: MockBackend | undefined
  let source: Server | undefined
  let application: Awaited<ReturnType<typeof electron.launch>> | undefined
  let cancelled = false
  const messages: string[] = []
  const rejectedHeaders: unknown[] = []
  const received: { path: string; range?: string }[] = []
  const profile = await mkdtemp(join(tmpdir(), 'streamworks-headers-'))
  try {
    const existing = await fetch('http://127.0.0.1:8472/api/state').then(r => r.ok).catch(() => false)
    if (!existing) backend = await startMockBackend({ port: 8472 })
    const fixturePath = join(profile, 'sample.mp4')
    execFileSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=64x64:r=10', '-t', '1', '-threads', '1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', fixturePath])
    const fixture = await readFile(fixturePath)
    source = createServer((request, response) => {
      if (request.url === '/session-start' || request.url === '/session-child') {
        if (request.url === '/session-child' && !request.headers.cookie?.includes('ephemeral=one')) { response.writeHead(403).end(); return }
        response.writeHead(200, { 'Content-Type': 'video/mp2t', 'Set-Cookie': 'ephemeral=one; Path=/session-child' }).end(Buffer.from([1, 2, 3, 4]))
        return
      }
      if (request.headers['user-agent'] !== 'Source UA' || request.headers.referer !== 'https://source.test/' || request.headers.origin !== 'https://source.test' || request.headers.cookie !== 'sid=source') {
        rejectedHeaders.push({ path: request.url, headers: request.headers })
        response.writeHead(403).end('missing source headers')
        return
      }
      const path = request.url ?? '/'
      received.push({ path, range: request.headers.range })
      if (path === '/empty') { response.writeHead(204).end(); return }
      if (path === '/loop') { response.writeHead(302, { Location: '/loop' }).end(); return }
      if (path === '/infinite.ts') {
        response.writeHead(200, { 'Content-Type': 'video/mp2t' })
        const timer = setInterval(() => response.write(Buffer.alloc(188, 71)), 20)
        response.on('close', () => { clearInterval(timer); cancelled = true })
        return
      }
      if (path === '/redirect.m3u8') { response.writeHead(302, { Location: '/master.m3u8' }).end(); return }
      if (path === '/master.m3u8') {
        response.writeHead(200, { 'Content-Type': 'application/vnd.apple.mpegurl' }).end('#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nmedia.m3u8\n')
        return
      }
      if (path === '/media.m3u8') {
        response.writeHead(200, { 'Content-Type': 'application/vnd.apple.mpegurl' }).end('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:1,\nsegment.ts\n#EXT-X-ENDLIST\n')
        return
      }
      if (path === '/sample.mp4') {
        if (request.headers.range === 'bytes=0-15') {
          response.writeHead(206, { 'Content-Type': 'video/mp4', 'Content-Range': `bytes 0-15/${fixture.length}`, 'Content-Length': '16' }).end(fixture.subarray(0, 16))
        } else response.writeHead(200, { 'Content-Type': 'video/mp4', 'Content-Length': String(fixture.length) }).end(fixture)
        return
      }
      response.writeHead(200, { 'Content-Type': 'application/octet-stream' }).end(Buffer.from([1, 2, 3, 4]))
    })
    await new Promise<void>(resolve => source!.listen(0, '127.0.0.1', resolve))
    const address = source.address()
    if (!address || typeof address === 'string') throw new Error('Origem sem porta')
    const base = `http://127.0.0.1:${address.port}`
    application = await electron.launch({ args: ['.', `--user-data-dir=${profile}`, '--no-sandbox', '--disable-gpu'], env: { ...process.env, STREAMWORKS_CLOSE_TO_TRAY: '0' } })
    application.process().stderr?.on("data", chunk => messages.push(chunk.toString()))
    const page = await application.firstWindow()
    await expect.poll(() => page.url()).toBe('http://127.0.0.1:8472/app/')
    const result = await page.evaluate(async (baseUrl) => {
      const api = (window as unknown as { electron: {
        streamProbe: (url: string, headers?: Record<string, string>) => Promise<{ ok: boolean; status?: number; finalUrl?: string; playbackContext?: string }>
      } }).electron
      const headers = { 'User-Agent': 'Source UA', Referer: 'https://source.test/', Origin: 'https://source.test', Cookie: 'sid=source', Host: 'evil.test', Connection: 'close' }
      const rejected = await api.streamProbe(`${baseUrl}/master.m3u8`)
      const probe = await api.streamProbe(`${baseUrl}/redirect.m3u8`, headers)
      const context = probe.playbackContext!
      const proxy = (url: string, mode = '') => `iptv://stream?url=${encodeURIComponent(url)}&context=${context}${mode ? `&mode=${mode}` : ''}`
      const checkedFetch = async (url: string, options?: RequestInit) => {
        try { return await fetch(url, options) } catch (error) { throw new Error(`${url}: ${String(error)}`, { cause: error }) }
      }
      const master = await checkedFetch(proxy(`${baseUrl}/redirect.m3u8`)).then(r => r.text())
      const variantUrl = master.split('\n').find(line => line.startsWith('iptv:'))!
      const variant = await checkedFetch(variantUrl).then(r => r.text())
      const children = [...variant.matchAll(/iptv:\/\/stream[^"\n]+/g)].map(match => match[0])
      const childStatuses = await Promise.all(children.map(url => checkedFetch(url).then(r => r.status)))
      const range = await checkedFetch(proxy(`${baseUrl}/sample.mp4`), { headers: { Range: 'bytes=0-15' } })
      const rangeBytes = (await range.arrayBuffer()).byteLength
      const relay = await checkedFetch(proxy(`${baseUrl}/media.m3u8`, 'hls-ts'))
      const relayBytes = (await relay.arrayBuffer()).byteLength
      const transcode = await checkedFetch(proxy(`${baseUrl}/sample.mp4`, 'hls-transcode'))
      const transcodeBytes = (await transcode.arrayBuffer()).byteLength
      const empty = await checkedFetch(proxy(`${baseUrl}/empty`))
      const emptyBytes = (await empty.arrayBuffer()).byteLength
      const infinite = await checkedFetch(proxy(`${baseUrl}/infinite.ts`))
      const reader = infinite.body!.getReader()
      await reader.read()
      await reader.cancel()
      const sessionProbe = await api.streamProbe(`${baseUrl}/session-start`, { 'User-Agent': 'Source UA' })
      const sessionProxy = (path: string) => `iptv://stream?url=${encodeURIComponent(`${baseUrl}${path}`)}&context=${sessionProbe.playbackContext}`
      await checkedFetch(sessionProxy('/session-start')).then(r => r.arrayBuffer())
      const sessionChild = await checkedFetch(sessionProxy('/session-child'))
      await sessionChild.arrayBuffer()
      const loop = await api.streamProbe(`${baseUrl}/loop`, headers)
      const unknown = await checkedFetch(`iptv://stream?url=${encodeURIComponent(`${baseUrl}/sample.mp4`)}&context=unknown`)
      return { rejected: rejected.status, probe, ok: probe.ok, finalUrl: probe.finalUrl, master, variant, childStatuses, rangeStatus: range.status, rangeBytes, contentRange: range.headers.get('content-range'), relayBytes, transcodeBytes, emptyStatus: empty.status, emptyBytes, sessionChild: sessionChild.status, loop, unknown: unknown.status }
    }, base)
    expect(result.rejected).toBe(403)
    expect(result.ok, JSON.stringify({ probe: result.probe, rejectedHeaders })).toBe(true)
    expect(result.finalUrl).toBe(`${base}/master.m3u8`)
    expect(result.master).toContain('&context=')
    expect(result.variant).not.toContain('sid=source')
    expect(result.childStatuses).toEqual([200, 200, 200])
    expect(result.rangeStatus).toBe(206)
    expect(result.rangeBytes).toBe(16)
    expect(result.contentRange).toMatch(/^bytes 0-15\//)
    expect(result.relayBytes).toBe(4)
    expect(result.transcodeBytes).toBeGreaterThan(100)
    expect(result.emptyStatus).toBe(204)
    expect(result.emptyBytes).toBe(0)
    expect(result.sessionChild).toBe(200)
    expect(result.loop.ok).toBe(false)
    expect(result.unknown).toBe(403)
    await expect.poll(() => cancelled).toBe(true)
    expect(received.some(r => r.path === '/sample.mp4' && r.range === 'bytes=0-15')).toBe(true)
    expect(received.some(r => r.path === '/segment.ts')).toBe(true)
  } catch (error) {
    console.error(JSON.stringify({ received, rejectedHeaders, messages: messages.filter(message => /error|fetch|protocol/i.test(message)) }))
    throw error
  } finally {
    await application?.close()
    if (source) await new Promise<void>((resolve, reject) => source!.close(error => error ? reject(error) : resolve()))
    await backend?.close()
    await rm(profile, { recursive: true, force: true })
  }
})
