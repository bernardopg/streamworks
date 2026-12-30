import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer, type Server } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const ID = 'br.com.bebitterbebetter.streamworks'
let sandbox = true
let cache: string

vi.mock('fs', async importOriginal => {
  const real = await importOriginal<typeof import('fs')>()
  return { ...real, existsSync: (path: string) => (path === '/.flatpak-info' ? sandbox : real.existsSync(path)) }
})

beforeEach(() => {
  vi.resetModules()
  sandbox = true
  cache = mkdtempSync(join(tmpdir(), 'hub-flatpak-'))
  vi.stubEnv('FLATPAK_ID', ID)
  vi.stubEnv('XDG_CACHE_HOME', cache)
})
afterEach(() => {
  vi.unstubAllEnvs()
  rmSync(cache, { recursive: true, force: true })
})

it('exige o arquivo do sandbox e o ID, porque a variável pode ser herdada', async () => {
  const { flatpakId, flatpakBackendEnvironment } = await import('./flatpak')
  expect(flatpakId()).toBe(ID)
  sandbox = false
  expect(flatpakId()).toBeNull()
  expect(flatpakBackendEnvironment()).toEqual({})
  sandbox = true
  vi.stubEnv('FLATPAK_ID', undefined)
  expect(flatpakId()).toBeNull()
})

it('põe os temporários no cache em disco e limpa a sobra uma única vez', async () => {
  const temporary = join(cache, 'streamworks-tmp')
  mkdirSync(temporary)
  writeFileSync(join(temporary, 'sobra.ts'), 'x')
  const { flatpakBackendEnvironment } = await import('./flatpak')
  expect(flatpakBackendEnvironment()).toEqual({
    TMPDIR: temporary,
    IPTV_TRANSCODE_HLS_DIR: join(temporary, 'transcode'),
    STREAMWORKS_PIPELINE_LOCK: join(temporary, 'pipeline.lock'),
  })
  expect(existsSync(join(temporary, 'sobra.ts'))).toBe(false)
  // O backend que reinicia não apaga o que uma etapa em andamento gravou.
  writeFileSync(join(temporary, 'em-uso.ts'), 'x')
  flatpakBackendEnvironment()
  expect(existsSync(join(temporary, 'em-uso.ts'))).toBe(true)
})

it('sem cache definido, não muda o ambiente do backend', async () => {
  vi.stubEnv('XDG_CACHE_HOME', undefined)
  const { flatpakBackendEnvironment } = await import('./flatpak')
  expect(flatpakBackendEnvironment()).toEqual({})
})

const listen = (port: number) => new Promise<Server>((done, fail) => {
  const server = createServer().once('error', fail)
  server.listen(port, '127.0.0.1', () => done(server))
})

it('guarda a porta própria, troca quando ela está ocupada e nunca escolhe a comum', async () => {
  const { flatpakBackendPort } = await import('./flatpak')
  const file = join(cache, 'backend-port')
  writeFileSync(file, 'lixo')
  const first = await flatpakBackendPort(cache)
  expect(first).not.toBe(8472)
  expect(readFileSync(file, 'utf8')).toBe(String(first))
  expect(await flatpakBackendPort(cache)).toBe(first)
  const other = await listen(first)
  try {
    const next = await flatpakBackendPort(cache)
    expect(next).not.toBe(first)
    expect(readFileSync(file, 'utf8')).toBe(String(next))
  } finally {
    other.close()
  }
})
