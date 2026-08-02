import { readFileSync } from 'fs'
import { resolve } from 'path'
import { describe, expect, it, vi } from 'vitest'

/**
 * Executa o sw.js real num `self` falso e exercita o handler de fetch.
 *
 * O bug que este teste tranca: com cache-first no shell, o index.html cacheado
 * continua apontando para os chunks do build anterior e o app roda uma versão
 * antiga indefinidamente, mesmo com build novo no disco.
 */
function loadServiceWorker(cacheEntries: Record<string, string>) {
  const source = readFileSync(
    resolve(__dirname, 'public/sw.js'),
    'utf-8',
  )

  const listeners = new Map<string, (event: unknown) => void>()
  const put = vi.fn()
  const deletedCaches: string[] = []
  const networkFetch = vi.fn(async (request: { url: string }) => ({
    ok: true,
    type: 'basic',
    clone: () => ({}),
    body: `network:${request.url}`,
  }))

  const cache = {
    match: async (request: { url: string }) => {
      const path = new URL(request.url).pathname
      return path in cacheEntries ? { body: `cache:${cacheEntries[path]}` } : undefined
    },
    put,
  }
  const caches = {
    open: async () => cache,
    keys: async () => ['streamworks-shell-v1', 'streamworks-shell-v2', 'unrelated'],
    delete: async (name: string) => { deletedCaches.push(name); return true },
  }

  const self = {
    location: { origin: 'http://127.0.0.1:8472' },
    skipWaiting: vi.fn(),
    clients: { claim: vi.fn().mockResolvedValue(undefined) },
    addEventListener: (type: string, handler: (event: unknown) => void) => {
      listeners.set(type, handler)
    },
    caches,
  }

  const run = new Function('self', 'caches', 'fetch', 'Response', 'URL', source)
  run(self, caches, networkFetch, { error: () => ({ body: 'error' }) }, URL)

  return { listeners, networkFetch, deletedCaches, self }
}

async function fetchThrough(
  sw: ReturnType<typeof loadServiceWorker>,
  url: string,
): Promise<{ body?: string } | undefined> {
  const handler = sw.listeners.get('fetch')
  expect(handler).toBeDefined()
  let responded: Promise<{ body?: string }> | undefined
  handler?.({
    request: { url, method: 'GET' },
    respondWith: (value: Promise<{ body?: string }>) => { responded = value },
  })
  return responded ? await responded : undefined
}

describe('sw.js — política de cache', () => {
  it('asset com hash vem do cache sem tocar a rede', async () => {
    const sw = loadServiceWorker({ '/app/assets/mpegts-Bu_os9YD.js': 'chunk' })
    const response = await fetchThrough(sw, 'http://127.0.0.1:8472/app/assets/mpegts-Bu_os9YD.js')
    expect(response?.body).toBe('cache:chunk')
    expect(sw.networkFetch).not.toHaveBeenCalled()
  })

  it('shell HTML vai à rede mesmo estando em cache', async () => {
    const sw = loadServiceWorker({ '/app/': 'index-antigo' })
    const response = await fetchThrough(sw, 'http://127.0.0.1:8472/app/')
    expect(sw.networkFetch).toHaveBeenCalled()
    expect(response?.body).toBe('network:http://127.0.0.1:8472/app/')
  })

  it('rede fora do ar volta ao shell cacheado', async () => {
    const sw = loadServiceWorker({ '/app/': 'index-antigo' })
    sw.networkFetch.mockRejectedValueOnce(new Error('offline'))
    const response = await fetchThrough(sw, 'http://127.0.0.1:8472/app/')
    expect(response?.body).toBe('cache:index-antigo')
  })

  it('API e stream não passam pelo cache', async () => {
    const sw = loadServiceWorker({})
    expect(await fetchThrough(sw, 'http://127.0.0.1:8472/api/state')).toBeUndefined()
    expect(await fetchThrough(sw, 'http://127.0.0.1:8472/stream-transcode?url=x')).toBeUndefined()
  })

  it('activate remove caches de versões anteriores e preserva os alheios', async () => {
    const sw = loadServiceWorker({})
    const handler = sw.listeners.get('activate')
    let pending: Promise<unknown> | undefined
    handler?.({ waitUntil: (value: Promise<unknown>) => { pending = value } })
    await pending
    expect(sw.deletedCaches).toEqual(['streamworks-shell-v1'])
  })
})
