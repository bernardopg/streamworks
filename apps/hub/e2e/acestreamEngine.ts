import { readFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { join } from 'node:path'

/**
 * Motor AceStream sintético (ADD-21): a sessão em JSON, a lista, os segmentos e
 * a parada, no formato da documentação do motor. A mídia é a da origem local do
 * `realBackend`; nada aqui fala com a rede P2P.
 */
export interface AcestreamEngine {
  url: string
  requests: () => string[]
  close: () => Promise<void>
}

const SEGMENTS = 6

export async function startAcestreamEngine(root: string): Promise<AcestreamEngine> {
  const requests: string[] = []
  let origin = ''
  const server = createServer((req, res) => {
    const { pathname, searchParams } = new URL(req.url ?? '/', 'http://motor')
    const json = (value: unknown) => res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(value))
    requests.push(pathname + (searchParams.get('method') ? `?method=${searchParams.get('method')}` : ''))
    const segment = /^\/ace\/c\/s1\/(\d)\.ts$/.exec(pathname)
    if (pathname === '/webui/api/service') json({ result: { version: '3.2.3', code: 3020300 }, error: null })
    else if (pathname === '/ace/manifest.m3u8') {
      json({ response: { playback_url: `${origin}/ace/m/x/s1.m3u8`, stat_url: `${origin}/ace/stat/x/s1`, command_url: `${origin}/ace/cmd/x/s1`, is_live: 1 }, error: null })
    } else if (pathname === '/ace/cmd/x/s1') json({ response: 'ok', error: null })
    else if (pathname === '/ace/m/x/s1.m3u8') {
      const list = Array.from({ length: SEGMENTS }, (_, n) => `#EXTINF:1.0,\n${origin}/ace/c/s1/${n}.ts`)
      res.writeHead(200, { 'Content-Type': 'application/vnd.apple.mpegurl' })
        .end(['#EXTM3U', '#EXT-X-VERSION:3', '#EXT-X-TARGETDURATION:1', '#EXT-X-MEDIA-SEQUENCE:0', ...list, '#EXT-X-ENDLIST', ''].join('\n'))
    } else if (segment) res.writeHead(200, { 'Content-Type': 'video/mp2t' }).end(readFileSync(join(root, 'media', 'live', `seg0${segment[1]}.ts`)))
    else res.writeHead(404).end()
  })
  await new Promise<void>(done => server.listen(0, '127.0.0.1', done))
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('motor sem porta')
  origin = `http://127.0.0.1:${address.port}`
  return { url: origin, requests: () => [...requests], close: () => new Promise(done => { server.close(() => done()); server.closeAllConnections() }) }
}
