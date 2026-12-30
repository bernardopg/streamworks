import { spawn, spawnSync, type ChildProcess } from 'node:child_process'
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { readFile, writeFile } from 'node:fs/promises'
import { createServer, type Server } from 'node:http'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { chromium, expect, test, type Browser, type Page } from '@playwright/test'
import { startFallbackOrigin, type FallbackOrigin } from './fallbackOrigin'

// HUB-05: o Flatpak instalado, aberto por `flatpak run` como a pessoa abre. O
// Playwright não lança processo dentro do sandbox, então entra pela porta de
// depuração, que o `--share=network` deixa visível. Quem roda é
// .github/workflows/flatpak.yml, com o Flatpak instalado do zero.
const id = process.env.STREAMWORKS_HUB_FLATPAK ?? ''
// Porta comum, onde um Hub nativo estaria. O Flatpak usa a sua, gravada no perfil.
const nativePort = 8472
let backend = ''
const debugPort = 9333
const data = join(homedir(), '.var', 'app', id)
const config = join(data, 'config')

// Os testes trocam fontes e ajustes, apagam a porta guardada e encerram o app.
// A recusa vem ao carregar o arquivo, antes de registrar qualquer passo: nem a
// limpeza final roda sobre a instalação de alguém.
if (id && process.env.STREAMWORKS_HUB_FLATPAK_DISPOSABLE !== '1' && existsSync(data) && readdirSync(data).length > 0) {
  throw new Error(`${data} já tem dados e o teste os apagaria. Use outro usuário ou, se o perfil for descartável, ` +
    'defina STREAMWORKS_HUB_FLATPAK_DISPOSABLE=1.')
}

test.skip(!id, 'defina STREAMWORKS_HUB_FLATPAK com o ID do Flatpak instalado')
test.describe.configure({ mode: 'serial' })

let hub: ChildProcess | undefined
let browser: Browser | undefined
let origin: FallbackOrigin | undefined
let log = ''
let native: Server | undefined
const nativeRequests: string[] = []
let launches = 0

test.afterEach(close)
test.beforeAll(async () => {
  // Hub nativo de mentira: compatível, então seria reaproveitado sem o isolamento.
  native = createServer((req, res) => {
    nativeRequests.push(req.url ?? '')
    res.writeHead(200, { 'Content-Type': 'application/json' })
      .end(JSON.stringify({ ok: true, web_app: true, api_version: 2, capabilities: ['scoped_job_control'] }))
  })
  await new Promise<void>((done, fail) => native!.once('error', fail).listen(nativePort, '127.0.0.1', done))
})
test.afterAll(async () => {
  // Só limpeza: um Hub que não fechou já reprovou o teste em close().
  spawnSync('flatpak', ['kill', id])
  await origin?.close()
  native?.close()
})

async function open(): Promise<Page> {
  log = ''
  hub = spawn('flatpak', ['run', id, `--remote-debugging-port=${debugPort}`], { stdio: ['ignore', 'pipe', 'pipe'] })
  // Um arquivo por abertura e por saída; o workflow os publica quando falha.
  launches += 1
  mkdirSync('test-results', { recursive: true })
  for (const name of ['stdout', 'stderr'] as const) {
    const file = join('test-results', `hub-${launches}-${name}.log`)
    appendFileSync(file, '')
    hub[name]!.on('data', chunk => {
      log += String(chunk)
      appendFileSync(file, chunk)
    })
  }
  // Só conecta com a janela já no endereço final: o Electron não anuncia ao
  // Playwright a janela criada depois da conexão.
  await expect.poll(async () => {
    const targets = await fetch(`http://127.0.0.1:${debugPort}/json/list`).then(res => res.json(), () => []) as { url: string }[]
    backend = targets.map(target => /^(http:\/\/127\.0\.0\.1:\d+)\/app\/$/.exec(target.url)?.[1]).find(Boolean) ?? ''
    return backend
  }, { timeout: 30_000, message: 'a janela carregou' }).not.toBe('')
  browser = await chromium.connectOverCDP(`http://127.0.0.1:${debugPort}`)
  const page = browser.contexts()[0].pages()[0]
  await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false', { timeout: 30_000 })
  return page
}

const running = () => spawnSync('ps', ['-eo', 'pid=,args='], { encoding: 'utf8' }).stdout.split('\n')
  .map(line => line.trim()).filter(line => /^\d+ \/app\/streamworks-hub\//.test(line))

/** Fecha pela janela, como a pessoa. Processo que fica para trás reprova. */
async function close() {
  if (!hub) return
  const [closing, connection] = [hub, browser]
  hub = browser = undefined
  // Fechar a janela derruba a própria conexão que leva o pedido.
  await connection?.contexts()[0]?.pages()[0]?.evaluate('window.electron.windowClose()').catch(() => {})
  await expect.poll(() => closing.exitCode ?? closing.signalCode, { timeout: 15_000, message: 'o Hub encerrou sozinho' }).toBe(0)
  // O processo sai antes de o Playwright saber. Sem esta espera, ele encerra o
  // trace de um contexto que ainda consta como aberto e reprova o teste.
  await expect.poll(() => connection?.isConnected() ?? false).toBe(false)
  await expect.poll(running, { message: 'nenhum processo ficou para trás' }).toEqual([])
}

const proc = (pid: number, file: string) => readFileSync(`/proc/${pid}/${file}`, 'utf8')
/** O kernel mostra as interfaces da rede em que o processo está. */
const interfaces = (pid: number) => [...proc(pid, 'net/dev').matchAll(/^\s*([^:\s]+):/gm)].map(match => match[1])
const profile = () => join(config, readdirSync(config).find(name => existsSync(join(config, name, 'workspace')))!)
const seccompFilters = (pid: number) => Number(/^Seccomp_filters:\s+(\d+)/m.exec(proc(pid, 'status'))?.[1])

test('abre a janela com o backend do pacote e avisa os limites do sandbox', async () => {
  const page = await open()
  await expect(page.getByText('Seus canais aparecem aqui')).toBeVisible()
  await page.evaluate(() => { location.hash = '#/operations/settings' })
  await page.getByRole('button', { name: 'Desktop', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Limites do Flatpak' })).toContainText('mpv externo')
  expect(await page.evaluate('window.electron.mpvCheck()')).toEqual({ available: false })
  expect(log).toContain('usando runtime Python portátil: /app/')
  // O Hub nativo que já ocupava a porta comum não recebeu nenhum pedido.
  expect(backend).not.toBe(`http://127.0.0.1:${nativePort}`)
  expect(nativeRequests).toEqual([])
})

test('o Chromium mantém o próprio sandbox, sem a rede do app', async () => {
  await open()
  const processes = running()
  expect(processes.length).toBeGreaterThan(0)
  expect(processes.filter(line => line.includes('--no-sandbox'))).toEqual([])
  const renderer = processes.find(line => line.includes('--type=renderer'))
  const server = processes.find(line => line.includes('control_room_server.py'))
  const [app, page] = [parseInt(server!), parseInt(renderer!)]
  // O backend tem a rede do sistema; o renderer, que abre conteúdo de fora, não.
  expect(interfaces(app).length).toBeGreaterThan(1)
  expect(interfaces(page).filter(name => name !== 'lo'), proc(page, 'status')).toEqual([])
  // Além do filtro do Flatpak, que o backend também tem, há o do Chromium.
  expect(seccompFilters(page)).toBeGreaterThan(seccompFilters(app))
})

test('canal coletado pela tela toca, também o que precisa de conversão', async () => {
  test.setTimeout(150_000)
  origin = await startFallbackOrigin()
  const { url } = origin
  const channels = { 'Canal Comum': 'h264', 'Canal Antigo': 'mpeg2' }
  origin.rule('/lista.m3u', (_request, res) => {
    res.writeHead(200, { 'Content-Type': 'audio/x-mpegurl' }).end('#EXTM3U\n' + Object.entries(channels).map(([name, format]) =>
      `#EXTINF:-1 tvg-id="${format}.br" tvg-name="${name}" tvg-country="BR" group-title="Esportes",${name}\n${url}/${format}/${format}/index.m3u8\n`).join(''))
    return true
  })
  const workspace = join(profile(), 'workspace')
  for (const [file, text] of Object.entries({
    'sources.txt': `sintetica|${url}/lista.m3u|country/br/test|lista do teste\n`,
    'source_allowlist.txt': '127.0.0.1\n', 'discovery_seeds.txt': '', 'epgs.txt': '', 'filters.txt': '',
  })) await writeFile(join(workspace, 'config', file), text)

  const previous = backend
  const page = await open()
  expect(backend).toBe(previous)
  // A configuração da pessoa sobrevive a uma nova abertura.
  expect(await readFile(join(workspace, 'config', 'source_allowlist.txt'), 'utf8')).toBe('127.0.0.1\n')
  for (const [tab, button, preset] of [['pipeline', /^Update/, 'update'], ['validate', /^Validar com/, 'fast']] as const) {
    await page.evaluate(hash => { location.hash = hash }, `#/operations/${tab}`)
    await page.getByRole('button', { name: button }).click()
    await expect.poll(async () => (await fetch(`${backend}/api/validate/status`)).json(), { timeout: 60_000 })
      .toMatchObject({ running: false, preset, exitcode: 0 })
  }
  for (const [name, engine] of [['Canal Comum', 'hls'], ['Canal Antigo', 'native']] as const) {
    await page.evaluate(() => { location.hash = '#/live/esportes' })
    await page.getByRole('button', { name: new RegExp(`Assistir ${name}`) }).first().click()
    await expect.poll(() => page.evaluate(() => {
      const video = document.querySelector('video')
      return video && video.currentTime > 1 && video.videoWidth > 0 ? video.dataset.streamEngine : null
    }), { timeout: 30_000, message: name }).toBe(engine)
    await page.mouse.move(400, 300)
    await page.getByLabel('Fechar player', { exact: true }).click()
  }
})

test('porta tomada e escolha que não pode ser gravada não levam a outro backend', async () => {
  const taken = new URL(backend)
  const requests: string[] = []
  const other = createServer((req, res) => {
    requests.push(req.url ?? '')
    res.end('{"ok":true}')
  })
  await new Promise<void>((done, fail) => other.once('error', fail).listen(Number(taken.port), '127.0.0.1', done))
  const saved = join(profile(), 'backend-port')
  rmSync(saved)
  // Uma pasta no lugar do arquivo faz a leitura e a gravação falharem.
  mkdirSync(saved)
  try {
    const page = await open()
    expect([taken.origin, `http://127.0.0.1:${nativePort}`]).not.toContain(backend)
    // Os dados deste Flatpak, e não os de outra instalação.
    await page.evaluate(() => { location.hash = '#/live/esportes' })
    await expect(page.getByRole('button', { name: /Assistir Canal Comum/ }).first()).toBeVisible()
    expect(requests).toEqual([])
    expect(nativeRequests).toEqual([])
  } finally {
    other.close()
  }
})
