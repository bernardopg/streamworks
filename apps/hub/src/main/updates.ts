import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { constants, existsSync } from 'node:fs'
import {
  access,
  chmod,
  link,
  lstat,
  mkdtemp,
  open,
  readFile,
  realpath,
  rename,
  rm,
  statfs,
  writeFile,
} from 'node:fs/promises'
import { dirname, isAbsolute, join, sep } from 'node:path'
import { promisify } from 'node:util'
import type { UpdateAction, UpdateState } from '../preload/updates'

const run = promisify(execFile)
const stable = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/
export const releases = 'https://github.com/bernardopg/streamworks/releases'

export function newer(candidate: string, current: string): boolean {
  if (!stable.test(candidate) || !stable.test(current)) return false
  const parts = current.split('.').map(BigInt)
  for (const [i, value] of candidate.split('.').map(BigInt).entries()) {
    if (value !== parts[i]) return value > parts[i]
  }
  return false
}

// Só aceitamos um arquivo particular em diretório do dono. APPIMAGE também
// existe no lançador do AUR e, sozinho, não autoriza substituir nada.
export async function imageIdentity(file: string | undefined, home: string, uid = process.getuid?.()) {
  if (!file || !isAbsolute(file) || !uid || file.startsWith('/usr/')) return null
  try {
    if ((await realpath(file)) !== file || !file.startsWith((await realpath(home)) + sep)) return null
    const dir = dirname(file)
    // Abre primeiro e confere o descritor: o arquivo conferido é o mesmo que
    // foi lido, mesmo que alguém troque o nome no meio. O_NONBLOCK evita que
    // um FIFO no lugar do arquivo prenda a consulta.
    const fd = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
    try {
      const [image, parent] = await Promise.all([fd.stat(), lstat(dir)])
      if (
        !image.isFile() ||
        image.nlink !== 1 ||
        image.uid !== uid ||
        parent.uid !== uid ||
        image.mode & 0o7022 ||
        parent.mode & 0o022 ||
        (image.mode & 0o700) !== 0o700 ||
        (parent.mode & 0o300) !== 0o300
      )
        return null
      await Promise.all([file, dir].map((path) => access(path, constants.W_OK | constants.X_OK)))
      // AppImage tipo 2 (ELF com marcador AI). Não confie só no ambiente herdado.
      const header = Buffer.alloc(11)
      await fd.read(header, 0, header.length, 0)
      if (header.readUInt32BE(0) !== 0x7f454c46 || header.readUIntBE(8, 3) !== 0x414902) return null
      return { ino: image.ino, dev: image.dev, mode: image.mode & 0o777, ctime: image.ctimeMs }
    } finally {
      await fd.close()
    }
  } catch {
    return null
  }
}

interface Options {
  current: string
  file?: string
  home: string
  data: string
  key: string
  api?: string
  downloads?: string
  free?: (dir: string) => Promise<number>
  notify: (version: string) => void
  changed?: (state: UpdateState) => void
}

async function freeBytes(dir: string) {
  const stats = await statfs(dir)
  return stats.bavail * stats.bsize
}

async function download(url: string, path: string, limit: number, exact = false) {
  const response = await fetch(url, { signal: AbortSignal.timeout(exact ? 900_000 : 30_000) })
  if (!response.ok || !response.body) throw Error('Download indisponível')
  const output = await open(path, 'wx', 0o600)
  const hash = createHash('sha256')
  let total = 0
  try {
    for await (const chunk of response.body) {
      total += chunk.length
      if (total > limit) throw Error('Download excedeu o limite')
      await output.writeFile(chunk)
      hash.update(chunk)
    }
    if (exact && total !== limit) throw Error('Download incompleto')
    await output.sync()
    return hash.digest('hex')
  } finally {
    await output.close()
  }
}

export class Updates {
  private readonly disabled: string
  private readonly original: ReturnType<typeof imageIdentity>
  private etag?: string
  private size = 0
  private checking = false
  private generation = 0
  state: UpdateState

  constructor(private readonly options: Options) {
    this.disabled = join(options.data, 'updates-disabled')
    this.state = { enabled: !existsSync(this.disabled), portable: false, phase: 'idle' }
    this.original = imageIdentity(options.file, options.home)
  }

  private change(patch: Partial<UpdateState>) {
    this.state = { ...this.state, ...patch }
    this.options.changed?.(this.state)
  }

  async check() {
    if (!this.state.enabled || this.checking || this.busy()) return
    this.checking = true
    const generation = this.generation
    try {
      const response = await fetch(
        this.options.api ?? 'https://api.github.com/repos/bernardopg/streamworks/releases/latest',
        {
          headers: this.etag ? { 'If-None-Match': this.etag } : {},
          signal: AbortSignal.timeout(15_000),
        },
      )
      if (!response.ok) return // Inclui 304. Mantém a oferta em cache.
      const release = await response.json()
      const version =
        typeof release.tag_name === 'string' && release.tag_name.startsWith('v')
          ? release.tag_name.slice(1)
          : ''
      const original = await this.original
      if (generation !== this.generation || this.busy()) return
      this.etag = response.headers.get('etag') ?? undefined
      if (release.draft !== false || release.prerelease !== false || !newer(version, this.options.current)) {
        this.change({ version: undefined })
        return
      }
      const name = imageName(version)
      this.size = release.assets.find((a: { name: string }) => a.name === name)?.size
      const portable =
        !!original &&
        Number.isSafeInteger(this.size) &&
        this.size > 0 &&
        existsSync('/usr/bin/gpg') &&
        existsSync('/usr/bin/gpgv') &&
        existsSync(this.options.key)
      const announce = version !== this.state.version
      this.change({ version, portable, phase: 'idle' })
      if (announce) this.options.notify(version)
    } catch {
      // Sem rede, tentamos de novo no próximo ciclo.
    } finally {
      this.checking = false
    }
  }

  private busy() {
    return this.state.phase === 'installing' || this.state.phase === 'restart'
  }

  async request(action: UpdateAction) {
    if (this.busy() || (action === 'disable' && !this.state.enabled)) return this.state
    if (action === 'enable' || action === 'disable') {
      const enabled = action === 'enable'
      if (enabled) await rm(this.disabled, { force: true })
      else await writeFile(this.disabled, '', { flag: 'wx' })
      this.generation++
      this.etag = undefined
      this.change({ enabled, phase: 'idle', version: undefined })
      if (enabled) void this.check()
    } else if (action === 'install' && this.state.enabled && this.state.version && this.state.portable) {
      const version = this.state.version
      this.change({ phase: 'installing' })
      try {
        await this.install(version)
      } catch {
        this.change({ phase: 'error' })
        return this.state
      }
      this.change({ phase: 'restart' })
    }
    return this.state
  }

  private async install(version: string) {
    const { file, home, key, downloads = releases + '/download', free = freeBytes } = this.options
    const original = await this.original
    if (!file || !original || (await free(dirname(file))) < this.size) throw Error('Sem espaço ou permissão')
    const dir = await mkdtemp(join(dirname(file), '.streamworks-'))
    const sums = join(dir, 'SHA256SUMS')
    const ring = join(dir, 'trusted.gpg')
    const next = join(dir, 'new')
    const backup = join(dir, 'previous')
    const base = downloads + '/v' + version + '/'
    const name = imageName(version)
    try {
      // A assinatura do manifesto vincula o hash ao nome e à versão solicitada.
      await download(base + 'SHA256SUMS', sums, 1024 * 1024)
      await download(base + 'SHA256SUMS.asc', sums + '.asc', 64 * 1024)
      await run('/usr/bin/gpg', ['--homedir', dir, '--no-options', '--batch', '--dearmor', '-o', ring, key], {
        timeout: 15000,
      })
      await run('/usr/bin/gpgv', ['--homedir', dir, '--keyring', ring, sums + '.asc', sums], {
        timeout: 15000,
      })
      const matches = (await readFile(sums, 'utf8'))
        .split('\n')
        .filter((line) => line.slice(64) === '  ' + name)
      const digest = matches[0]?.slice(0, 64)
      if (matches.length !== 1 || !/^[a-f0-9]{64}$/.test(digest)) throw Error('Manifesto inválido')
      if ((await download(base + name, next, this.size, true)) !== digest) throw Error('Hash incorreto')
      await chmod(next, original.mode)
      const current = await imageIdentity(file, home)
      if (
        !current ||
        current.dev !== original.dev ||
        current.ino !== original.ino ||
        current.ctime !== original.ctime
      )
        throw Error('O arquivo mudou durante a atualização')
      // O nome em uso nunca fica vazio, mesmo se a última operação falhar.
      await link(file, backup)
      await rename(backup, file + '.previous')
      try {
        await rename(next, file)
      } catch (err) {
        // Não deixe um segundo link para o atual impedir nova tentativa.
        await rm(file + '.previous')
        throw err
      }
    } finally {
      await rm(dir, { recursive: true, force: true }).catch(() => {})
    }
  }
}

function imageName(version: string) {
  return 'StreamWorks-Hub-' + version + '-x86_64.AppImage'
}
