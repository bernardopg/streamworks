import { expect, it, vi } from 'vitest'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { createServer } from 'node:http'
import { mkdtemp, chmod, readFile, writeFile, rm, rename, open, symlink, readdir } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { imageIdentity, newer, Updates } from './updates'

// Pelo descritor: o arquivo olhado é o que está no nome naquele instante.
async function identity(path: string) {
  const fd = await open(path)
  try {
    const { ino, mode } = await fd.stat()
    return { ino, mode }
  } finally {
    await fd.close()
  }
}

const oldImage = Buffer.from('\x7fELFxxxxAI\x02antiga')

it('só aceita versões estáveis estritamente maiores', () => {
  expect(newer('1.10.0', '1.9.9')).toBe(true)
  for (const v of ['1.9.9', '0.99.0', '1.10.0-rc', '2.0', '2.01.0', '../../2.0.0'])
    expect(newer(v, '1.9.9')).toBe(false)
})

it('protege pacotes, links, arquivos sem permissão e de outro dono', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'hub-'))
  const file = join(dir, 'hub')
  try {
    await writeFile(file, 'original', { mode: 0o755 })
    expect(await imageIdentity(file, dir)).toBeNull()
    await writeFile(file, oldImage)
    await symlink(file, file + '-link')
    expect(await imageIdentity(undefined, dir)).toBeNull()
    expect(await imageIdentity('/usr/lib/streamworks/hub', '/')).toBeNull()
    expect(await imageIdentity(file + '-link', dir)).toBeNull()
    expect(await imageIdentity(file, dir, 1234567)).toBeNull()
    expect(await imageIdentity(file, dir)).toBeTruthy()
    await chmod(file, 0o555)
    expect(await imageIdentity(file, dir)).toBeNull()
    await chmod(dir, 0o555)
    await chmod(file, 0o755)
    expect(await imageIdentity(file, dir)).toBeNull()
  } finally {
    await chmod(dir, 0o700)
    await rm(dir, { recursive: true })
  }
})

it('atualiza pelo HTTP local com GPG real e permite voltar ao inode anterior', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'hub-'))
  const file = join(dir, 'hub')
  const key = join(dir, 'public.asc')
  const name = 'StreamWorks-Hub-2.0.0-x86_64.AppImage'
  const body = Buffer.concat([oldImage, Buffer.from(' nova versão')])
  const manifest = createHash('sha256').update(body).digest('hex') + '  ' + name + '\n'
  let signature: Buffer
  let fault = ''
  let checks = 0
  let downloads = 0
  let etag = ''
  const server = createServer((req, res) => {
    if (req.url === '/latest') {
      checks++
      if (fault === 'offline') {
        req.socket.destroy()
        return
      }
      etag = req.headers['if-none-match'] ?? ''
      if (etag) {
        res.writeHead(304).end()
        return
      }
      res.setHeader('etag', '"v2"')
      res.end(
        JSON.stringify({
          tag_name: 'v2.0.0',
          draft: fault === 'draft',
          prerelease: fault === 'rc',
          assets: [{ name, size: body.length }],
        }),
      )
      return
    }
    downloads++
    if (req.url === '/v2.0.0/SHA256SUMS') res.end(fault === 'signature' ? manifest + '\n' : manifest)
    else if (req.url === '/v2.0.0/SHA256SUMS.asc') res.end(signature)
    else if (req.url === '/v2.0.0/' + name)
      res.end(fault === 'short' ? body.subarray(1) : fault === 'hash' ? Buffer.alloc(body.length) : body)
    else res.writeHead(404).end()
  })
  try {
    const gpg = (...args: string[]) => execFileSync('gpg', ['--homedir', dir, '--batch', ...args])
    gpg(
      '--pinentry-mode',
      'loopback',
      '--passphrase',
      '',
      '--quick-gen-key',
      'Teste <test@example.invalid>',
      'ed25519',
      'sign',
      '0',
    )
    await writeFile(key, gpg('--armor', '--export'))
    await writeFile(join(dir, 'sums'), manifest)
    signature = gpg('--armor', '--output', '-', '--detach-sign', join(dir, 'sums'))
    await writeFile(file, oldImage, { mode: 0o750 })
    const old = await identity(file)
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
    const address = server.address()
    if (!address || typeof address === 'string') throw Error()
    const base = 'http://127.0.0.1:' + address.port
    const notify = vi.fn()
    const options = {
      file,
      home: dir,
      key,
      data: dir,
      current: '1.0.0',
      api: base + '/latest',
      downloads: base,
      notify,
      free: async () => (fault === 'space' ? 0 : 1e9),
    }
    for (fault of ['draft', 'rc', 'offline']) {
      const ignored = new Updates(options)
      await ignored.check()
      expect(ignored.state.version).toBeUndefined()
      expect(ignored.state.phase).toBe('idle')
    }
    fault = ''
    const updates = new Updates(options)
    await updates.check()
    await updates.check()
    expect(etag).toBe('"v2"')
    expect(notify).toHaveBeenCalledTimes(1)
    expect(downloads).toBe(0)
    expect(updates.state.version).toBe('2.0.0')
    for (fault of ['signature', 'short', 'hash', 'space']) {
      await updates.request('install')
      expect(updates.state.phase).toBe('error')
      expect((await identity(file)).ino).toBe(old.ino)
      expect(await readFile(file)).toEqual(oldImage)
      expect(await readdir(dir)).not.toContain('hub.previous')
    }
    fault = ''
    await updates.request('install')
    expect(updates.state.phase).toBe('restart')
    expect(await readFile(file)).toEqual(body)
    expect((await identity(file)).mode).toBe(old.mode)
    expect((await identity(file + '.previous')).ino).toBe(old.ino)
    await rename(file + '.previous', file)
    expect(await readFile(file)).toEqual(oldImage)
    await new Updates(options).request('disable')
    const disabled = new Updates(options)
    expect(disabled.state.enabled).toBe(false)
    const before = checks
    await disabled.check()
    expect(checks).toBe(before)
    await rm(join(dir, 'updates-disabled'))
    const packaged = new Updates({ ...options, file: undefined })
    await packaged.check()
    expect(packaged.state).toMatchObject({ portable: false, version: '2.0.0' })
    const count = downloads
    await packaged.request('install')
    expect(downloads).toBe(count)
    const replaced = new Updates(options)
    await replaced.check()
    await rename(file, file + '.away')
    await writeFile(file, oldImage, { mode: 0o750 })
    await replaced.request('install')
    expect(replaced.state.phase).toBe('error')
    expect(await readFile(file)).toEqual(oldImage)
  } finally {
    server.close()
    await rm(dir, { recursive: true, force: true })
  }
})
