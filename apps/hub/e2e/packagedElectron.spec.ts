import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { _electron, expect, test, type ElectronApplication, type Page } from '@playwright/test'
import { startFallbackOrigin, type FallbackOrigin } from './fallbackOrigin'

// COV-14: o app como a pessoa o instala. Backend, Python e renderer vêm do
// pacote, e a pasta pessoal começa vazia. `npm run package:linux:dir` monta o
// pacote em `dist/linux-unpacked`; a variável evita testar um pacote antigo.
const packageDir = resolve(process.env.STREAMWORKS_HUB_PACKAGE ?? '')
const executablePath = join(packageDir, 'streamworks-hub')
const backend = 'http://127.0.0.1:8472'
const template = join(packageDir, 'resources', 'streamworks-template')

test.skip(!process.env.STREAMWORKS_HUB_PACKAGE, 'defina STREAMWORKS_HUB_PACKAGE com a pasta do pacote')
test.describe.configure({ mode: 'serial' })

let home: string
let workspace: string
let origin: FallbackOrigin

test.beforeAll(async () => {
  test.setTimeout(120_000)
  expect(existsSync(executablePath), `pacote montado em ${packageDir}`).toBe(true)
  home = await mkdtemp(join(tmpdir(), 'hub-pacote-'))
  workspace = join(home, 'perfil', 'workspace')
  origin = await startFallbackOrigin()
})

test.afterAll(async () => {
  await origin?.close()
  if (home) await rm(home, { recursive: true, force: true })
})

/** Abre o pacote sem nada do ambiente do repositório. */
async function launch(): Promise<{ app: ElectronApplication; page: Page }> {
  const { PATH = '', DISPLAY = '', XAUTHORITY = '', XDG_RUNTIME_DIR = '', WAYLAND_DISPLAY = '' } = process.env
  const app = await _electron.launch({
    executablePath,
    args: ['--no-sandbox', `--user-data-dir=${join(home, 'perfil')}`],
    env: { PATH, DISPLAY, XAUTHORITY, XDG_RUNTIME_DIR, WAYLAND_DISPLAY, HOME: home, LANG: 'C.UTF-8', STREAMWORKS_CLOSE_TO_TRAY: '0' },
  })
  const page = await app.firstWindow()
  await expect.poll(() => page.url(), { timeout: 30_000 }).toBe(`${backend}/app/`)
  await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false', { timeout: 30_000 })
  return { app, page }
}

/** Dispara uma etapa pela tela e espera o fim dela no servidor. */
async function run(page: Page, tab: string, button: RegExp, preset: string) {
  await page.evaluate(hash => { location.hash = hash }, `#/operations/${tab}`)
  await page.getByRole('button', { name: button }).click()
  await expect.poll(async () => (await fetch(`${backend}/api/validate/status`)).json(), { timeout: 60_000 })
    .toMatchObject({ running: false, preset, exitcode: 0 })
}

test('primeiro uso sobe o backend do pacote e deixa a configuração pronta', async () => {
  const { app, page } = await launch()
  try {
    await expect(page.getByText('Seus canais aparecem aqui')).toBeVisible()
    expect((await readdir(join(workspace, 'config'))).sort()).toEqual((await readdir(join(template, 'config'))).sort())
    const processes = spawnSync('ps', ['-eo', 'args'], { encoding: 'utf8' }).stdout
    expect(processes).toContain(`${packageDir}/resources/python/bin/python3 -I -u ${workspace}/src/control_room_server.py`)
  } finally {
    await app.close()
  }
  await expect.poll(() => fetch(`${backend}/api/state`).then(() => 'no ar', () => 'encerrado')).toBe('encerrado')
})

test('pacote leva só o app compilado, sem configuração local', async () => {
  const listed = spawnSync('node_modules/.bin/asar', ['list', join(packageDir, 'resources', 'app.asar')], { encoding: 'utf8' })
  expect(listed.status, listed.stderr).toBe(0)
  const files = listed.stdout.trim().split('\n')
  expect(files).toContain('/out/main/index.js')
  expect(files.filter(file => !/^\/(out|package\.json|node_modules(\/[^/]+(\/LICENSE[^/]*)?)?)(\/|$)/.test(file))).toEqual([])
  const tracked = spawnSync('git', ['ls-files', 'config'], { cwd: '../..', encoding: 'utf8' }).stdout.trim().split('\n')
  expect((await readdir(join(template, 'config'))).map(file => `config/${file}`).sort()).toEqual(tracked.sort())
})

test('atualização de versão mantém a configuração da pessoa e traz os arquivos novos', async () => {
  await writeFile(join(workspace, 'config', 'filters.txt'), 'grupo que eu escondi\n')
  await rm(join(workspace, 'config', 'logo_aliases.txt'))
  const { app } = await launch()
  await app.close()
  expect(await readFile(join(workspace, 'config', 'filters.txt'), 'utf8')).toBe('grupo que eu escondi\n')
  expect(await readFile(join(workspace, 'config', 'logo_aliases.txt'), 'utf8'))
    .toBe(await readFile(join(template, 'config', 'logo_aliases.txt'), 'utf8'))
})

test('catálogo coletado pela tela aparece e toca, também o canal que precisa de conversão', async () => {
  test.setTimeout(150_000)
  const channels = { 'Canal Comum': 'h264', 'Canal Antigo': 'mpeg2' }
  origin.rule('/lista.m3u', (_request, res) => {
    res.writeHead(200, { 'Content-Type': 'audio/x-mpegurl' }).end('#EXTM3U\n' + Object.entries(channels).map(([name, format]) =>
      `#EXTINF:-1 tvg-id="${format}.br" tvg-name="${name}" tvg-country="BR" group-title="Esportes",${name}\n${origin.url}/${format}/${format}/index.m3u8\n`).join(''))
    return true
  })
  const config = (file: string, text: string) => writeFile(join(workspace, 'config', file), text)
  await config('sources.txt', `sintetica|${origin.url}/lista.m3u|country/br/test|lista do teste\n`)
  await config('source_allowlist.txt', '127.0.0.1\n')
  await config('discovery_seeds.txt', '')
  await config('epgs.txt', '')
  await config('filters.txt', '')
  const { app, page } = await launch()
  try {
    await run(page, 'pipeline', /^Update/, 'update')
    await run(page, 'validate', /^Validar com/, 'fast')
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
  } finally {
    await app.close()
  }
})
