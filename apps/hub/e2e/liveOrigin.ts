import { spawnSync } from 'node:child_process'
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer, type ServerResponse } from 'node:http'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

/**
 * Origem ao vivo sintética que cai sob comando, em HLS (`/<canal>/index.m3u8`)
 * e em MPEG-TS contínuo (`/<canal>/live.ts`). Serve aos testes do Hub e, pela
 * linha de comando, ao app Android:
 *
 *   node apps/hub/e2e/liveOrigin.ts 8766
 *   curl http://127.0.0.1:8766/ctl/um/ended
 *
 * - `on`: no ar. Voltar a `on` recomeça a numeração, como a origem que reinicia.
 * - `ended`: a lista ganha `#EXT-X-ENDLIST`; o MPEG-TS fecha e depois recusa.
 * - `down`: HTTP 503 e conexões abertas cortadas.
 * - `stall`: a lista para de crescer e o MPEG-TS fica aberto sem dados.
 */
export type LiveMode = 'on' | 'ended' | 'down' | 'stall'

export interface LiveOrigin {
  url: string
  set: (channel: string, mode: LiveMode) => void
  requests: () => string[]
  /** Segundo da transmissão que está indo ao ar agora. */
  position: (channel: string) => number
  close: () => Promise<void>
}

const CLIP_SECONDS = 180
/** Faixa na imagem com o segundo da transmissão em binário (o bit menor à
 * esquerda, branco é 1): diz o que está na tela, qualquer que seja o player. */
export const CLOCK = { bits: 8, top: 110, height: 20 }
const WINDOW = 6

interface State { mode: LiveMode; since: number; heldAt: number }

const H264 = ['-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-profile:v', 'baseline']
/** Nenhum navegador toca: o Hub precisa converter. */
export const MPEG2 = ['-c:v', 'mpeg2video', '-q:v', '4', '-pix_fmt', 'yuv420p']

export async function startLiveOrigin(port = 0, codec = H264): Promise<LiveOrigin> {
  const dir = mkdtempSync(join(tmpdir(), 'streamworks-live-'))
  const made = spawnSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y',
    '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25',
    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100',
    '-f', 'lavfi', '-i', `color=size=${CLOCK.bits}x2:rate=25,format=gray,geq=lum='if(mod(floor(T/pow(2,X)),2),255,0)',scale=320:${CLOCK.height}:flags=neighbor`,
    '-filter_complex', `[0][2]overlay=0:${CLOCK.top}[v]`, '-map', '[v]', '-map', '1',
    '-t', String(CLIP_SECONDS), ...codec, '-g', '25', '-c:a', 'aac', '-b:a', '64k',
    '-f', 'hls', '-hls_time', '1', '-hls_list_size', '0',
    '-hls_segment_filename', join(dir, 'seg%d.ts'), join(dir, 'all.m3u8')])
  if (made.status !== 0) {
    rmSync(dir, { recursive: true, force: true })
    throw new Error('ffmpeg não gerou a mídia ao vivo')
  }

  const states = new Map<string, State>()
  const requests: string[] = []
  const open = new Map<ServerResponse, string>()
  const state = (name: string): State => {
    let found = states.get(name)
    // O canal já estava no ar antes do primeiro espectador.
    if (!found) states.set(name, found = { mode: 'on', since: Date.now() - WINDOW * 1000, heldAt: 0 })
    return found
  }
  const newest = (s: State) => Math.min(CLIP_SECONDS - 1, Math.floor(((s.mode === 'on' ? Date.now() : s.heldAt) - s.since) / 1000))
  const set = (name: string, mode: LiveMode) => {
    const s = state(name)
    const now = Date.now()
    if (mode === 'on') s.since = now - WINDOW * 1000
    else if (s.mode === 'on') s.heldAt = now
    s.mode = mode
    if (mode === 'ended' || mode === 'down') {
      for (const [res, channel] of open) {
        if (channel !== name) continue
        if (mode === 'ended') res.end()
        else res.destroy()
      }
    }
  }

  const server = createServer((req, res) => {
    const path = new URL(req.url ?? '/', 'http://origin').pathname
    const [, name = '', file = '', extra = ''] = path.split('/')
    requests.push(path)
    if (name === 'ctl') {
      set(file, extra as LiveMode)
      res.writeHead(204).end()
      return
    }
    const s = state(name)
    if (s.mode === 'down' || (s.mode === 'ended' && file === 'live.ts')) {
      res.writeHead(503).end()
      return
    }
    if (file === 'index.m3u8') {
      const last = newest(s)
      const first = Math.max(0, last - WINDOW + 1)
      const lines = ['#EXTM3U', '#EXT-X-VERSION:3', '#EXT-X-TARGETDURATION:1', `#EXT-X-MEDIA-SEQUENCE:${first}`]
      for (let i = first; i <= last; i++) lines.push('#EXTINF:1.0,', `seg${i}.ts`)
      if (s.mode === 'ended') lines.push('#EXT-X-ENDLIST')
      res.writeHead(200, { 'Content-Type': 'application/vnd.apple.mpegurl', 'Cache-Control': 'no-store' }).end(`${lines.join('\n')}\n`)
      return
    }
    if (file === 'live.ts') {
      res.writeHead(200, { 'Content-Type': 'video/mp2t' })
      open.set(res, name)
      let next = Math.max(0, newest(s) - WINDOW + 1)
      const push = () => {
        while (s.mode === 'on' && next <= newest(s)) res.write(readFileSync(join(dir, `seg${next++}.ts`)))
      }
      push()
      const timer = setInterval(push, 200)
      res.on('close', () => { clearInterval(timer); open.delete(res) })
      return
    }
    const segment = resolve(dir, file)
    if (!segment.startsWith(dir) || !existsSync(segment)) {
      res.writeHead(404).end()
      return
    }
    res.writeHead(200, { 'Content-Type': 'video/mp2t' }).end(readFileSync(segment))
  })
  await new Promise<void>(done => server.listen(port, '127.0.0.1', done))
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('origem sem porta')
  return {
    url: `http://127.0.0.1:${address.port}`,
    set,
    requests: () => [...requests],
    position: name => (Date.now() - state(name).since) / 1000,
    close: async () => {
      server.closeAllConnections()
      await new Promise<void>(done => server.close(() => done()))
      rmSync(dir, { recursive: true, force: true })
    },
  }
}

if (import.meta.main) {
  const origin = await startLiveOrigin(Number(process.argv[2] ?? 8766))
  console.log(origin.url)
  process.once('SIGTERM', () => { void origin.close().then(() => process.exit(0)) })
}
