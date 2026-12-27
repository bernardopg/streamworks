import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer as createHttp, type IncomingMessage, type RequestListener, type ServerResponse } from 'node:http'
import { createServer as createHttps } from 'node:https'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

/**
 * Origem que força cada desvio do player (docs/architecture/playback.md).
 *
 * `/<caso>/<formato>/<arquivo>`: `h264` toca em qualquer navegador; `mpeg2`
 * (vídeo) e `latm` (áudio) não tocam em nenhum e obrigam a converter. O teste
 * decide, por caso, o que a origem recusa e a quem.
 */
export interface OriginRequest {
  path: string
  /** Pedido do próprio navegador, e não do servidor, do FFmpeg ou do Electron. */
  browser: boolean
}

/** Devolve `true` quando já respondeu. */
export type Rule = (req: OriginRequest, res: ServerResponse, raw: IncomingMessage) => boolean

export interface FallbackOrigin {
  url: string
  certificate?: string
  file: (path: string) => Buffer
  requests: (prefix: string) => OriginRequest[]
  rule: (prefix: string, rule: Rule) => void
  close: () => Promise<void>
}

const TYPES: Record<string, string> = {
  m3u8: 'application/vnd.apple.mpegurl', ts: 'video/mp2t', mp4: 'video/mp4', mpd: 'application/dash+xml',
}

function run(command: string, args: string[]) {
  const done = spawnSync(command, args, { encoding: 'utf8' })
  if (done.status !== 0) throw new Error(`${command}: ${done.stderr}`)
}

const H264 = ['-c:v', 'libx264', '-preset', 'ultrafast', '-profile:v', 'baseline', '-g', '25']

function makeMedia(dir: string) {
  for (const [name, codec] of [
    ['h264', H264],
    ['latm', H264],
    ['mpeg2', ['-c:v', 'mpeg2video', '-q:v', '4', '-g', '25']],
  ] as const) {
    const latm = name === 'latm'
    const out = join(dir, name)
    mkdirSync(join(out, 'dash'), { recursive: true })
    run('ffmpeg', ['-v', 'error', '-nostdin', '-y',
      '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25',
      '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
      '-t', '60', ...codec, '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '64k',
      ...(latm ? ['-mpegts_flags', '+latm'] : []), join(out, 'live.ts')])
    run('ffmpeg', ['-v', 'error', '-nostdin', '-y',
      '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25',
      '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
      '-t', '60', ...codec, '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '64k',
      '-f', 'hls', '-hls_time', '2', '-hls_list_size', '0',
      ...(latm ? ['-hls_segment_options', 'mpegts_flags=+latm'] : []),
      '-hls_segment_filename', join(out, 'seg%d.ts'), join(out, 'index.m3u8')])
    if (latm) continue
    run('ffmpeg', ['-v', 'error', '-nostdin', '-y', '-i', join(out, 'live.ts'), '-c', 'copy',
      '-movflags', '+faststart', join(out, 'filme.mp4')])
  }
  run('ffmpeg', ['-v', 'error', '-nostdin', '-y', '-i', join(dir, 'h264', 'filme.mp4'), '-c', 'copy',
    '-f', 'dash', join(dir, 'h264', 'dash', 'index.mpd')])
}

export async function startFallbackOrigin({ tls = false } = {}): Promise<FallbackOrigin> {
  const dir = mkdtempSync(join(tmpdir(), 'streamworks-fallback-'))
  const requests: OriginRequest[] = []
  const rules = new Map<string, Rule>()
  const file = (path: string) => readFileSync(join(dir, path))
  const answer: RequestListener = (raw, res) => {
    const path = new URL(raw.url ?? '/', 'http://origin').pathname
    const request = { path, browser: Boolean(raw.headers['sec-fetch-mode']) }
    requests.push(request)
    // Depois de recarregar, o endereço volta à origem, não ao cache HTTP.
    res.setHeader('Cache-Control', 'no-store')
    for (const [prefix, rule] of rules) {
      if (path.startsWith(prefix) && rule(request, res, raw)) return
    }
    // O primeiro nível é só o nome do caso.
    const target = resolve(dir, path.split('/').slice(2).join('/'))
    if (!target.startsWith(dir) || !existsSync(target)) { res.writeHead(404).end(); return }
    const body = readFileSync(target)
    const range = /bytes=(\d+)-(\d*)/.exec(raw.headers.range ?? '')
    const type = TYPES[target.split('.').at(-1)!] ?? 'video/iso.segment'
    if (!range) {
      res.writeHead(200, { 'Content-Type': type, 'Content-Length': body.length, 'Accept-Ranges': 'bytes' }).end(body)
      return
    }
    const start = Number(range[1])
    const end = range[2] ? Math.min(Number(range[2]), body.length - 1) : body.length - 1
    res.writeHead(206, {
      'Content-Type': type, 'Content-Range': `bytes ${start}-${end}/${body.length}`,
      'Content-Length': end - start + 1, 'Accept-Ranges': 'bytes',
    }).end(body.subarray(start, end + 1))
  }
  let certificate: string | undefined
  try {
    makeMedia(dir)
    if (tls) {
      certificate = join(dir, 'origem.pem')
      run('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=127.0.0.1',
        '-addext', 'subjectAltName=IP:127.0.0.1', '-keyout', join(dir, 'origem.key'), '-out', certificate])
    }
  } catch (error) {
    rmSync(dir, { recursive: true, force: true })
    throw error
  }
  const server = certificate
    ? createHttps({ cert: readFileSync(certificate), key: file('origem.key') }, answer)
    : createHttp(answer)
  await new Promise<void>(done => server.listen(0, '127.0.0.1', done))
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('origem sem porta')
  return {
    url: `${tls ? 'https' : 'http'}://127.0.0.1:${address.port}`,
    certificate,
    file,
    requests: prefix => requests.filter(request => request.path.startsWith(prefix)),
    rule: (prefix, rule) => { rules.set(prefix, rule) },
    close: async () => {
      server.closeAllConnections()
      await new Promise<void>(done => server.close(() => done()))
      rmSync(dir, { recursive: true, force: true })
    },
  }
}
