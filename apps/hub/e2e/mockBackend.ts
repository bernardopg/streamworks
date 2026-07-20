import { createReadStream, existsSync, statSync } from 'node:fs'
import { createServer, type Server } from 'node:http'
import { extname, resolve, sep } from 'node:path'

const CONTENT_TYPES: Record<string, string> = {
  '.css': 'text/css; charset=utf-8',
  '.html': 'text/html; charset=utf-8',
  '.ico': 'image/x-icon',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.webmanifest': 'application/manifest+json',
}

export interface MockBackend {
  baseUrl: string
  stateRequests: () => number
  close: () => Promise<void>
}

export async function startMockBackend(options: {
  port?: number
  startingFailures?: number
} = {}): Promise<MockBackend> {
  const rendererRoot = resolve('out/renderer')
  if (!existsSync(resolve(rendererRoot, 'index.html'))) {
    throw new Error('Renderer ausente; execute npm run build antes do E2E')
  }

  let stateRequests = 0
  const server = createServer((request, response) => {
    const url = new URL(request.url ?? '/', 'http://127.0.0.1')
    if (url.pathname === '/api/state') {
      stateRequests += 1
      if (stateRequests <= (options.startingFailures ?? 0)) {
        response.writeHead(503, { 'Content-Type': 'application/json; charset=utf-8' })
        response.end(JSON.stringify({ ok: false, error: 'backend starting' }))
        return
      }
      response.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' })
      response.end(JSON.stringify({
        ok: true,
        api_version: 3,
        capabilities: ['scoped_job_control'],
        mpv: { running: false, socket: '' },
        mpv_available: false,
        dashboard: '',
        hls_proxy: true,
        web_app: true,
      }))
      return
    }
    if (url.pathname === '/api/categories') {
      response.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' })
      response.end(JSON.stringify({ ok: true, run_id: 'e2e', categories: [] }))
      return
    }

    const relative = url.pathname.startsWith('/app/')
      ? url.pathname.slice('/app/'.length)
      : url.pathname.slice(1)
    const requested = relative === '' ? 'index.html' : decodeURIComponent(relative)
    const file = resolve(rendererRoot, requested)
    if (file !== rendererRoot && !file.startsWith(`${rendererRoot}${sep}`)) {
      response.writeHead(400).end()
      return
    }
    const candidate = existsSync(file) && statSync(file).isFile()
      ? file
      : resolve(rendererRoot, 'index.html')
    response.writeHead(200, {
      'Content-Type': CONTENT_TYPES[extname(candidate)] ?? 'application/octet-stream',
      'Cache-Control': 'no-store',
    })
    createReadStream(candidate).pipe(response)
  })

  await listen(server, options.port ?? 0)
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('Mock backend sem porta TCP')
  return {
    baseUrl: `http://127.0.0.1:${address.port}`,
    stateRequests: () => stateRequests,
    close: () => close(server),
  }
}

function listen(server: Server, port: number): Promise<void> {
  return new Promise((resolveListen, reject) => {
    server.once('error', reject)
    server.listen(port, '127.0.0.1', () => {
      server.removeListener('error', reject)
      resolveListen()
    })
  })
}

function close(server: Server): Promise<void> {
  return new Promise((resolveClose, reject) => {
    server.close(error => error ? reject(error) : resolveClose())
  })
}
