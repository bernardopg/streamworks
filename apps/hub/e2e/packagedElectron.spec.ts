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
      `#EXTINF:-1 tvg-id="${format}.br" tvg-name="${name}" tvg-country="BR" group-title="Esportes",${name}\n${origin.url}/${format}/${format}/index.m3u8\n`).join('') +
      `#EXTINF:-1 tvg-name="Filme Sintético (2020)" tvg-country="BR" group-title="Filmes",Filme Sintético (2020)\n${origin.url}/filme/h264/filme.mp4\n`)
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

test('filme coletado pela tela é achado na busca, avança, volta e retoma depois de reabrir o app', async () => {
  test.setTimeout(120_000)
  const position = (page: Page) => page.evaluate(() => {
    const video = document.querySelector('video')
    return video && !video.paused && !video.seeking && video.videoWidth > 0 ? video.currentTime : -1
  })
  const between = async (page: Page, from: number, to: number) => {
    await expect.poll(() => position(page), { timeout: 20_000 }).toBeGreaterThan(from)
    expect(await position(page)).toBeLessThan(to)
  }
  const search = async (page: Page, text: string) => {
    await page.keyboard.press('Control+k')
    await page.getByLabel('Buscar por canal, filme ou série').fill(text)
  }
  let { app, page } = await launch()
  try {
    // Sem filme publicado, a tela leva à etapa que o publica.
    await page.evaluate(() => { location.hash = '#/cinema' })
    await page.getByRole('link', { name: 'Abrir o Pipeline' }).click()
    await run(page, 'pipeline', /^Filmes e séries/, 'vod')

    // A busca, com e sem acento, acha canal e filme.
    await page.evaluate(() => { location.hash = '#/live/esportes' })
    await search(page, 'comúm')
    await expect(page.getByRole('dialog').getByText('Canal Comum').first()).toBeVisible()
    await page.getByLabel('Buscar por canal, filme ou série').fill('sintetico')
    await page.getByRole('dialog').getByText('Filmes', { exact: true }).click()
    await page.getByRole('dialog').getByText(/Filme Sintético/).first().click()
    await between(page, 1, 15)

    const slider = page.getByRole('slider', { name: 'Posição do vídeo' })
    for (const target of [40, 10, 30]) {
      await page.mouse.move(400, 300)
      const box = (await slider.boundingBox())!
      await slider.click({ position: { x: box.width * target / 60, y: box.height / 2 } })
      await between(page, target, target + 8)
    }

    // Voltar fecha o player e deixa a pessoa onde estava.
    await page.keyboard.press('Escape')
    await expect(page.locator('video')).toHaveCount(0)
    await expect(page).toHaveURL(/#\/live\/esportes$/)
  } finally {
    await app.close()
  }
  ;({ app, page } = await launch())
  try {
    await page.evaluate(() => { location.hash = '#/cinema' })
    await page.getByRole('button', { name: /Filme Sintético/ }).first().click()
    await between(page, 30, 45)
  } finally {
    await app.close()
  }
})
