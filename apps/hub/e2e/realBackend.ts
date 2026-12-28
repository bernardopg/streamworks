import { spawn, spawnSync, type ChildProcess } from 'node:child_process'
import { createHash } from 'node:crypto'
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer, type Server } from 'node:http'
import { tmpdir } from 'node:os'
import { dirname, extname, join, resolve } from 'node:path'

/**
 * COV-12: o `control_room_server.py` de verdade, isolado numa raiz temporária.
 *
 * O servidor deriva todos os caminhos da pasta acima de `src/` (`ROOT`), então
 * a fixture monta uma raiz própria com uma cópia dos arquivos versionados de
 * `src/` e `config/`, playlists sintéticas e o renderer compilado. Nada lê nem
 * grava o `data/` do checkout (que em produção é bind mount do Docker), e o
 * `config/gui_settings.json` local, que pode apontar para uma playlist remota
 * privada, fica de fora por não ser versionado.
 *
 * A mídia vem de uma origem HTTP local: HLS e MP4 gerados com `ffmpeg` na hora.
 * Sem `ffmpeg`, `mediaAvailable` é falso e os testes de reprodução pulam.
 */

const repoRoot = resolve(import.meta.dirname, '../../..')

export interface SyntheticChannel {
  id: string
  name: string
  group: string
  country?: string
  /** Caminho na origem local (`/live/index.m3u8`) ou URL absoluta. */
  path: string
}

export interface RealBackend {
  baseUrl: string
  originUrl: string
  root: string
  mediaAvailable: boolean
  /** Pedidos que a origem de mídia recebeu, na ordem (`GET /live/index.m3u8`). */
  originRequests: () => string[]
  originRanges: () => number[]
  serverLog: () => string
  readRootFile: (relative: string) => string | null
  close: () => Promise<void>
}

export const DEFAULT_CHANNELS: SyntheticChannel[] = [
  { id: 'esporte-um.br', name: 'Esporte Um', group: 'Esportes', path: '/live/index.m3u8' },
  { id: 'noticias-dia.br', name: 'Notícias do Dia', group: 'Notícias', path: '/news/index.m3u8' },
  { id: 'filme-classico.br', name: 'Filme Clássico', group: 'Filmes', path: '/movie/clip.mp4' },
]

function trackedFiles(directory: string): string[] {
  const listed = spawnSync('git', ['ls-files', '-z', directory], { cwd: repoRoot, encoding: 'utf8' })
  if (listed.status !== 0) throw new Error(`git ls-files ${directory} falhou: ${listed.stderr}`)
  return listed.stdout.split('\0').filter(Boolean)
}

function makeMedia(mediaDir: string): boolean {
  if (spawnSync('ffmpeg', ['-version'], { stdio: 'ignore' }).status !== 0) return false
  const common = ['-hide_banner', '-loglevel', 'error', '-y',
    '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25',
    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100',
    '-t', '6', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
    '-profile:v', 'baseline', '-g', '25', '-c:a', 'aac', '-b:a', '64k']
  for (const name of ['live', 'news']) {
    mkdirSync(join(mediaDir, name), { recursive: true })
    const hls = spawnSync('ffmpeg', [...common, '-f', 'hls', '-hls_time', '1', '-hls_list_size', '0',
      '-hls_segment_filename', join(mediaDir, name, 'seg%02d.ts'), join(mediaDir, name, 'index.m3u8')])
    if (hls.status !== 0) return false
  }
  mkdirSync(join(mediaDir, 'movie'), { recursive: true })
  const mp4 = spawnSync('ffmpeg', [...common, '-movflags', '+faststart', join(mediaDir, 'movie', 'clip.mp4')])
  return mp4.status === 0
}

const CONTENT_TYPES: Record<string, string> = {
  '.m3u8': 'application/vnd.apple.mpegurl',
  '.ts': 'video/mp2t',
  '.mp4': 'video/mp4',
  '.mp3': 'audio/mpeg',
  '.mkv': 'video/x-matroska',
  '.json': 'application/json',
}

async function startOrigin(mediaDir: string, requests: string[], ranges: number[]): Promise<{ server: Server; url: string }> {
  const server = createServer((req, res) => {
    const path = new URL(req.url ?? '/', 'http://origin').pathname
    requests.push(`${req.method} ${path}`)
    const file = resolve(mediaDir, `.${path}`)
    if (!file.startsWith(mediaDir) || !existsSync(file)) {
      res.writeHead(404).end()
      return
    }
    const body = readFileSync(file)
    const range = /bytes=(\d+)-(\d*)/.exec(req.headers.range ?? '')
    const type = CONTENT_TYPES[extname(file)] ?? 'application/octet-stream'
    if (range) {
      const start = Number(range[1])
      ranges.push(start)
      const end = range[2] ? Number(range[2]) : body.length - 1
      res.writeHead(206, {
        'Content-Type': type,
        'Content-Range': `bytes ${start}-${end}/${body.length}`,
        'Content-Length': end - start + 1,
        'Accept-Ranges': 'bytes',
      }).end(body.subarray(start, end + 1))
      return
    }
    res.writeHead(200, { 'Content-Type': type, 'Content-Length': body.length, 'Accept-Ranges': 'bytes' }).end(body)
  })
  await new Promise<void>(done => server.listen(0, '127.0.0.1', done))
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('origem sem porta')
  return { server, url: `http://127.0.0.1:${address.port}` }
}

function pythonBin(): string {
  if (process.env.STREAMWORKS_E2E_PYTHON) return process.env.STREAMWORKS_E2E_PYTHON
  const venv = join(repoRoot, '.venv', 'bin', 'python')
  return existsSync(venv) ? venv : 'python3'
}

async function freePort(): Promise<number> {
  const probe = createServer()
  await new Promise<void>(done => probe.listen(0, '127.0.0.1', done))
  const address = probe.address()
  await new Promise<void>(done => probe.close(() => done()))
  if (!address || typeof address === 'string') throw new Error('sem porta livre')
  return address.port
}

export interface RealBackendOptions {
  channels?: SyntheticChannel[]
  /** `true` publica os quatro cards padrão; uma lista de nomes, um card por nome. */
  indexedCatalog?: boolean | string[]
  /** O Electron só reaproveita backend na 8472; o navegador usa porta livre. */
  port?: number
  /** AUD-42: cada item vira `data/run-state/run-<run_id>.json`. */
  runState?: Record<string, unknown>[]
  /** AUD-42: grava `data/run-state/publish-source.json` (host só de publicação). */
  publishTarget?: boolean
  /**
   * Runs com snapshot íntegro em `playlists/snapshots/<run_id>/`: a playlist
   * sintética e um `manifest.json` com o sha256 dela, como o pipeline grava.
   */
  snapshots?: string[]
  /** Run apontado por `playlists/current.json` (precisa estar em `snapshots`). */
  currentRunId?: string
  /**
   * ADD-14: arquivos JSON servidos pela origem local (caminho -> conteúdo; texto
   * vai como está, para simular resposta inválida). Libera a origem para addons.
   */
  addonFiles?: (originUrl: string) => Record<string, unknown>
  /** Ambiente extra do servidor, a partir da origem local. */
  env?: (originUrl: string) => Record<string, string>
  /** Certificado (PEM) da origem HTTPS sintética, em que o servidor passa a confiar. */
  originCertificate?: string
}

function writeJson(file: string, value: unknown): void {
  mkdirSync(dirname(file), { recursive: true })
  writeFileSync(file, `${JSON.stringify(value, null, 2)}\n`)
}

/**
 * Publica o MP4 de teste no mesmo formato SQLite que o Cinema consome. `others`
 * são endereços completos de outras fontes do mesmo título.
 */
export function publishMovie(backend: RealBackend, file = 'clip.mp4', others: string[] = []): void {
  const script = `
from pathlib import Path
import hashlib, json, sys
from iptv_vod_catalog import VOD_SNAPSHOT_CONTRACT
from iptv_pipeline import Entry
from iptv_vod import build_vod_database

entries = [Entry(source="fixture", source_url="https://example.invalid/test.m3u",
                 source_group="country/br/test", source_notes="", title="Filme Clássico",
                 url=url, attrs={"group-title":"Filmes","iptv-vod-kind":"movie"})
           for url in sys.argv[1:]]
playlists = Path("../playlists").resolve()
snapshot = playlists / "vod-snapshots" / "e2e"
snapshot.mkdir(parents=True)
database = snapshot / "vod.db"
build_vod_database(entries, database, run_id="e2e")
manifest = {"run_id":"e2e", "contract":VOD_SNAPSHOT_CONTRACT,
            "sha256":{"vod.db":hashlib.sha256(database.read_bytes()).hexdigest()}}
(snapshot / "manifest.json").write_text(json.dumps(manifest))
(playlists / "vod-current.json").write_text(json.dumps({"run_id":"e2e", "snapshot":str(snapshot)}))
`
  const result = spawnSync(pythonBin(), ['-c', script, `${backend.originUrl}/movie/${file}`, ...others], {
    cwd: join(backend.root, 'src'), env: { PATH: process.env.PATH }, encoding: 'utf8',
  })
  if (result.status !== 0) throw new Error(result.stderr)
}

// O logo só existe no índice e no cache. O proxy precisa autorizá-lo antes
// de ler o cache, sem consultar DNS nem usar uma imagem externa.
function writeCatalog(root: string, origin: string, names: string[]) {
  const script = `
import json, sys
from pathlib import Path
import channel_index
from control_room_server import _write_logo_proxy_cache

cards = []
named = [(f"card-{i}", name, "BR", "ok", False, ["live"]) for i, name in enumerate(json.loads(sys.argv[2]))]
for key, name, country, health, adult, paths in named or [
    ("arena-ar", "Arena Sul", "AR", "ok", False, ["ar"]),
    ("arena-br", "Arena Brasil", "BR", "ok", False, ["live", "news"]),
    ("reserva", "Arena Reserva", "BR", "falhou", False, ["reserva"]),
    ("restrito", "Arena Restrita", "BR", "ok", True, ["restrito"]),
]:
    logo = f"http://logos.invalid/{key}.svg"
    _write_logo_proxy_cache(logo, b'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><circle cx="16" cy="16" r="15" fill="blue"/></svg>', "image/svg+xml")
    variants = [
        dict(id=path, title=f"BRUTO | {name} [1080p] {path}", url=f"{sys.argv[1]}/{path}/index.m3u8",
             source=path, logo=logo, tvg_id="", label=path, country=country,
             quality="HD", format="HLS", health=health, reason="")
        for path in paths
    ]
    cards.append(dict(key=key, name=name, brand="Arena", genre="esportes",
                      sports=[], adult=adult, logo=logo, logo_candidates=[], variants=variants))
channel_index.write(Path("../data/channel_index.db"), cards, {"run_id":"e2e", "cards":str(len(cards))})
`
  const result = spawnSync(pythonBin(), ['-c', script, origin, JSON.stringify(names)], {
    cwd: join(root, 'src'), env: { PATH: process.env.PATH, HOME: join(root, 'home') }, encoding: 'utf8',
  })
  if (result.status !== 0) throw new Error(result.stderr)
}

export async function startRealBackend(options: RealBackendOptions = {}): Promise<RealBackend> {
  const channels = options.channels ?? DEFAULT_CHANNELS
  const root = mkdtempSync(join(tmpdir(), 'streamworks-e2e-'))
  for (const file of [...trackedFiles('src'), ...trackedFiles('config')]) {
    const target = join(root, file)
    mkdirSync(dirname(target), { recursive: true })
    cpSync(join(repoRoot, file), target)
  }
  const renderer = join(repoRoot, 'apps', 'hub', 'out', 'renderer')
  if (!existsSync(join(renderer, 'index.html'))) throw new Error('renderer não compilado: rode `npm run build` antes')
  // Cópia, não symlink: o servidor resolve o caminho real e recusa arquivo
  // fora da pasta servida (proteção contra escape por link).
  cpSync(renderer, join(root, 'apps', 'hub', 'out', 'renderer'), { recursive: true })

  const mediaDir = join(root, 'media')
  mkdirSync(mediaDir)
  const mediaAvailable = makeMedia(mediaDir)
  const requests: string[] = []
  const ranges: number[] = []
  const origin = await startOrigin(mediaDir, requests, ranges)
  for (const [path, value] of Object.entries(options.addonFiles?.(origin.url) ?? {})) {
    const file = join(mediaDir, path)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, typeof value === 'string' ? value : JSON.stringify(value))
  }

  const current = join(root, 'playlists', 'current')
  mkdirSync(current, { recursive: true })
  mkdirSync(join(root, 'data'), { recursive: true })
  const playlist = ['#EXTM3U']
  for (const channel of channels) {
    const url = channel.path.startsWith('http') ? channel.path : `${origin.url}${channel.path}`
    playlist.push(
      `#EXTINF:-1 tvg-id="${channel.id}" tvg-name="${channel.name}" tvg-country="${channel.country ?? 'BR'}" group-title="${channel.group}",${channel.name}`,
      url,
    )
  }
  const playlistText = `${playlist.join('\n')}\n`
  writeFileSync(join(current, 'functional.m3u'), playlistText)

  const manifests: Record<string, Record<string, unknown>> = {}
  for (const runId of options.snapshots ?? []) {
    const snapshot = join(root, 'playlists', 'snapshots', runId)
    mkdirSync(snapshot, { recursive: true })
    writeFileSync(join(snapshot, 'functional.m3u'), playlistText)
    manifests[runId] = {
      run_id: runId,
      artifacts: ['functional.m3u'],
      sha256: { 'functional.m3u': createHash('sha256').update(playlistText).digest('hex') },
    }
    writeJson(join(snapshot, 'manifest.json'), manifests[runId])
  }
  if (options.currentRunId) {
    const manifest = manifests[options.currentRunId]
    if (!manifest) throw new Error(`currentRunId sem snapshot: ${options.currentRunId}`)
    writeJson(join(root, 'playlists', 'current.json'), {
      ...manifest,
      snapshot: join(root, 'playlists', 'snapshots', options.currentRunId),
    })
  }
  for (const state of options.runState ?? []) {
    writeJson(join(root, 'data', 'run-state', `run-${String(state.run_id)}.json`), state)
  }
  if (options.publishTarget) {
    writeJson(join(root, 'data', 'run-state', 'publish-source.json'), { role: 'publish-target' })
  }

  const port = options.port ?? await freePort()
  const log: string[] = []
  // Ambiente mínimo: nada de token do Telegram, proxy ou credencial do shell.
  const env = {
    PATH: process.env.PATH ?? '/usr/bin:/bin',
    HOME: join(root, 'home'),
    LANG: 'C.UTF-8',
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONUNBUFFERED: '1',
    // Rede interna é recusada por padrão; só o teste de addon a libera.
    ...(options.addonFiles ? { STREAMWORKS_ADDON_ALLOWED_HOSTS: '127.0.0.1' } : {}),
    ...options.env?.(origin.url),
    ...(options.originCertificate ? { SSL_CERT_FILE: options.originCertificate } : {}),
  }
  mkdirSync(env.HOME)
  if (options.indexedCatalog) writeCatalog(root, origin.url, Array.isArray(options.indexedCatalog) ? options.indexedCatalog : [])
  const child: ChildProcess = spawn(pythonBin(), [join(root, 'src', 'control_room_server.py'), '--port', String(port)], {
    cwd: root,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  child.stdout?.on('data', chunk => log.push(String(chunk)))
  child.stderr?.on('data', chunk => log.push(String(chunk)))

  const baseUrl = `http://127.0.0.1:${port}`
  const deadline = Date.now() + 30_000
  for (;;) {
    if (child.exitCode !== null) throw new Error(`servidor saiu com ${child.exitCode}:\n${log.join('')}`)
    try {
      const response = await fetch(`${baseUrl}/api/state`)
      if (response.ok) break
    } catch {
      // Ainda subindo.
    }
    if (Date.now() > deadline) throw new Error(`servidor não respondeu em 30 s:\n${log.join('')}`)
    await new Promise(done => setTimeout(done, 200))
  }

  return {
    baseUrl,
    originUrl: origin.url,
    root,
    mediaAvailable,
    originRequests: () => [...requests],
    originRanges: () => [...ranges],
    serverLog: () => log.join(''),
    readRootFile: relative => {
      const file = join(root, relative)
      return existsSync(file) ? readFileSync(file, 'utf8') : null
    },
    close: async () => {
      if (child.exitCode === null) {
        child.kill('SIGTERM')
        await new Promise<void>(done => {
          const timer = setTimeout(() => { child.kill('SIGKILL'); done() }, 5_000)
          child.once('exit', () => { clearTimeout(timer); done() })
        })
      }
      await new Promise<void>(done => origin.server.close(() => done()))
      rmSync(root, { recursive: true, force: true })
    },
  }
}
