import { spawn, spawnSync, type ChildProcess } from 'node:child_process'
import { existsSync } from 'node:fs'
import { mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { _electron, expect, test, type ElectronApplication, type Page } from '@playwright/test'
import { startFallbackOrigin, type FallbackOrigin } from './fallbackOrigin'
import { CLOCK, MPEG2, startLiveOrigin, type LiveOrigin } from './liveOrigin'
import { openPackagedApp, type PackagedApp } from './packagedApp'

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
let live: LiveOrigin
let liveOld: LiveOrigin

test.beforeAll(async () => {
  test.setTimeout(120_000)
  expect(existsSync(executablePath), `pacote montado em ${packageDir}`).toBe(true)
  home = await mkdtemp(join(tmpdir(), 'hub-pacote-'))
  workspace = join(home, 'perfil', 'workspace')
  origin = await startFallbackOrigin()
  live = await startLiveOrigin()
  liveOld = await startLiveOrigin(0, MPEG2)
})

test.afterAll(async () => {
  await origin?.close()
  await live?.close()
  await liveOld?.close()
  if (home) await rm(home, { recursive: true, force: true })
})

/** Argumentos e ambiente do pacote, sem nada do ambiente do repositório. */
function clean() {
  const { PATH = '', DISPLAY = '', XAUTHORITY = '', XDG_RUNTIME_DIR = '', WAYLAND_DISPLAY = '' } = process.env
  return {
    args: ['--no-sandbox', `--user-data-dir=${join(home, 'perfil')}`],
    env: { PATH, DISPLAY, XAUTHORITY, XDG_RUNTIME_DIR, WAYLAND_DISPLAY, HOME: home, LANG: 'C.UTF-8', STREAMWORKS_CLOSE_TO_TRAY: '0' },
  }
}

async function launch(): Promise<{ app: ElectronApplication; page: Page }> {
  const app = await _electron.launch({ executablePath, ...clean() })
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
      `#EXTINF:-1 tvg-id="continuo.br" tvg-name="Canal Contínuo" tvg-country="BR" group-title="Esportes",Canal Contínuo\n${live.url}/continuo/index.m3u8\n` +
      `#EXTINF:-1 tvg-id="convertido.br" tvg-name="Canal Convertido" tvg-country="BR" group-title="Esportes",Canal Convertido\n${liveOld.url}/convertido/index.m3u8\n` +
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

// Fluxo 8 de docs/platforms/device-flows.md. As duas saídas que o app tem no
// Linux (src/main/desktop.ts): minimizar a janela e, com "Minimizar para a
// bandeja" ligado, fechar a janela, que só a esconde.
test.describe('segundo plano', () => {
  // Mais que os 8 s de atraso que o player tolera e que os 10 s em que o
  // Chromium ainda decodifica vídeo com a janela oculta.
  const AWAY_MS = 12_000
  // Quanto o atraso pode crescer até o fim da segunda saída; o defeito somava os
  // 12 s de cada uma. Quem segue tocando só perde a leitura: até 0,5 s em cada
  // uma, com passo de 1 s na tela.
  const NEVER_STOPPED_S = 2
  // O canal convertido perde também o recomeço, uns 0,6 s por saída. Com duas
  // saídas e duas leituras a conta chega a 2,2 s: medido de 1,1 a 2,1 s no CI.
  const CONVERTED_S = 3
  // Pausado, o hls.js reabre a três segmentos da borda, e a lista que ele tem
  // pode estar um segmento velha: medido até 2,1 s. Três segmentos de 1 s.
  const REJOINED_S = 3
  // Relógio do vídeo contra o da máquina: até 0,55 s no recomeço do convertido.
  const CLOCK_S = 1
  const exits = ['minimizar', 'bandeja'] as const
  let manager: ChildProcess

  interface Moment {
    state: string; minimized: boolean; shown: boolean; audible: boolean
    at: number; clock: number; frames: number; paused: boolean; muted: boolean; volume: number; engine: string
  }

  test.beforeAll(async () => {
    manager = spawn('python3', ['e2e/windowManager.py'], { stdio: ['ignore', 'pipe', 'inherit'] })
    await new Promise((ready, reject) => {
      manager.stdout!.once('data', ready)
      manager.once('exit', code => { reject(new Error(`gerenciador de janelas saiu com ${code}`)) })
    })
  })
  test.afterAll(() => { manager?.kill() })

  const pause = (ms: number) => new Promise(done => setTimeout(done, ms))

  async function moment(app: PackagedApp): Promise<Moment> {
    const video = await app.renderer<object>(`(() => {
      const video = document.querySelector('video')
      return { state: document.visibilityState, at: Date.now() / 1000, clock: video.currentTime, paused: video.paused, muted: video.muted, volume: video.volume,
        frames: video.getVideoPlaybackQuality().totalVideoFrames, engine: video.dataset.streamEngine }
    })()`)
    const window = await app.main<object>('({ minimized: win.isMinimized(), shown: win.isVisible(), audible: win.webContents.isCurrentlyAudible() })')
    return { ...video, ...window } as Moment
  }

  /** Segundo da transmissão que a janela mostra, lido na faixa de `liveOrigin`. */
  const onScreen = (app: PackagedApp) => app.main<number>(`win.webContents.executeJavaScript(\`(() => {
      const video = document.querySelector('video')
      const box = video.getBoundingClientRect()
      const scale = Math.min(box.width / video.videoWidth, box.height / video.videoHeight)
      return { scale: scale / innerWidth, x: (box.x + (box.width - video.videoWidth * scale) / 2) / innerWidth,
        y: (box.y + (box.height - video.videoHeight * scale) / 2) / innerWidth, width: video.videoWidth }
    })()\`).then(async at => {
      const image = await win.webContents.capturePage()
      const { width } = image.getSize()
      const pixels = image.toBitmap()
      let second = 0
      for (let bit = 0; bit < ${CLOCK.bits}; bit++) {
        const x = Math.round((at.x + at.scale * at.width * (bit + 0.5) / ${CLOCK.bits}) * width)
        const y = Math.round((at.y + at.scale * ${CLOCK.top + CLOCK.height / 2}) * width)
        if (pixels[(y * width + x) * 4 + 1] > 127) second += 2 ** bit
      }
      return second
    })`)

  /** Distância do ao vivo, em segundos, do que está na tela. */
  async function behind(app: PackagedApp, source: LiveOrigin, channel: string) {
    const reads: number[] = []
    for (let i = 0; i < 6; i++) {
      reads.push(source.position(channel) - await onScreen(app))
      await pause(250)
    }
    return Math.min(...reads)
  }

  /** O vídeo anda no ritmo do relógio e com quadros novos (25 por segundo). */
  async function playing(app: PackagedApp) {
    await expect(async () => {
      const from = await moment(app)
      await pause(1_000)
      const to = await moment(app)
      expect(to.state).toBe('visible')
      expect(Math.abs((to.clock - from.clock) - (to.at - from.at))).toBeLessThan(0.3)
      expect(to.frames - from.frames).toBeGreaterThan(15)
    }).toPass({ timeout: 10_000 })
  }

  async function open(sound: boolean) {
    const { args, env } = clean()
    const app = await openPackagedApp(executablePath, `${backend}/app/`, args, env)
    await app.renderer(`localStorage.setItem('iptv_muted', '${sound ? 0 : 1}'); location.reload()`)
    return app
  }

  async function watch(app: PackagedApp, hash: string, card: RegExp) {
    await app.withPage(async page => {
      await expect(page.getByRole('main', { name: 'Biblioteca IPTV' })).toHaveAttribute('aria-busy', 'false', { timeout: 30_000 })
      await page.evaluate(to => { location.hash = to }, hash)
      await page.getByRole('button', { name: card }).first().click()
      await expect.poll(() => page.evaluate(() => (document.querySelector('video')?.currentTime ?? 0) > 1), { timeout: 30_000 }).toBe(true)
    })
    await playing(app)
  }

  /** Sai pelo botão da janela, fica fora e volta, conferindo a imagem nos três tempos. */
  async function leave(app: PackagedApp, how: typeof exits[number], sound: boolean, keepsPlaying: boolean) {
    await app.renderer(`window.electron.setMinimizeToTray(${how === 'bandeja'})`)
    const before = await moment(app)
    await app.renderer(`document.querySelector('[aria-label="${how === 'bandeja' ? 'Fechar' : 'Minimizar'} janela"]').click()`)
    const away = { state: 'hidden', shown: false, minimized: how === 'minimizar', paused: !keepsPlaying }
    // Sem esta prova o teste mediria uma janela aberta.
    await expect.poll(() => moment(app), { timeout: 5_000 }).toMatchObject(away)
    const start = await moment(app)
    await pause(AWAY_MS)
    const end = await moment(app)
    // Só há som fora da tela se já havia antes de sair.
    expect(end).toMatchObject({ ...away, audible: sound })
    const ran = end.clock - start.clock
    // O mesmo caminho do clique na bandeja e de abrir o app de novo: showMainWindow.
    await app.main(`void electron.app.emit('second-instance', {}, [], '')`)
    await expect.poll(() => moment(app), { timeout: 5_000 }).toMatchObject({
      state: 'visible', shown: true, minimized: false, paused: false, muted: before.muted, volume: before.volume,
    })
    const back = await moment(app)
    await playing(app)
    return { ran, left: start.clock, away: end.at - start.at, framesAway: end.frames - start.frames,
      jump: back.clock - end.clock, sinceReturn: back.at - end.at }
  }

  const report = (what: string, values: Record<string, number>) => {
    const text = `${what}: ${Object.entries(values).map(([key, value]) => `${key} ${value.toFixed(2)}`).join(', ')}`
    test.info().annotations.push({ type: 'segundo plano', description: text })
    console.log(text)
  }

  for (const [name, sound, engine, keepsPlaying] of [
    ['Canal Contínuo', true, 'hls', true],
    // O Chromium pausa vídeo mudo fora da tela, e o hls.js acompanha a borda.
    ['Canal Contínuo', false, 'hls', false],
    // Pelo FFmpeg não há como voltar à borda: o player não deixa pausar.
    ['Canal Convertido', false, 'native', true],
  ] as const) {
    test(`${name} ${sound ? 'com' : 'sem'} som volta perto do ao vivo`, async () => {
      test.setTimeout(120_000)
      const [source, channel] = engine === 'hls' ? [live, 'continuo'] : [liveOld, 'convertido']
      const app = await open(sound)
      try {
        source.set(channel, 'on')
        await watch(app, '#/live/esportes', new RegExp(`Assistir ${name}`))
        expect((await moment(app)).engine).toBe(engine)
        // Os controles somem da frente da faixa em 3 s. A saída do FFmpeg para uma
        // vez perto dos 8 s de vídeo e perde 2,7 s, com a janela aberta ou não.
        await expect.poll(async () => (await moment(app)).clock, { timeout: 20_000 }).toBeGreaterThan(engine === 'native' ? 12 : 5)
        const lagBefore = await behind(app, source, channel)
        for (const how of exits) {
          const { ran, away, framesAway } = await leave(app, how, sound, keepsPlaying)
          const lagBack = await behind(app, source, channel)
          await pause(3_000)
          const lagLater = await behind(app, source, channel)
          report(`${name}, ${sound ? 'com' : 'sem'} som, ${how}`, { lagBefore, lagBack, lagLater, away, ran, framesAway })
          if (keepsPlaying) expect(Math.abs(ran - away)).toBeLessThan(CLOCK_S)
          // Contra o começo, e não contra a saída anterior: atraso que soma reprova.
          const limit = !keepsPlaying ? REJOINED_S : engine === 'native' ? CONVERTED_S : NEVER_STOPPED_S
          for (const lag of [lagBack, lagLater]) expect(lag - lagBefore).toBeLessThan(limit)
        }
      } finally {
        await app.close()
      }
    })
  }

  for (const sound of [true, false]) {
    test(`filme ${sound ? 'com som segue tocando' : 'sem som espera'} e volta no mesmo ponto`, async () => {
      test.setTimeout(120_000)
      const app = await open(sound)
      try {
        await watch(app, '#/cinema', /Filme Sintético/)
        for (const how of exits) {
          // Abaixo de 30 s o filme sai de "Continuar assistindo", por onde ele abre.
          await app.renderer(`document.querySelector('video').currentTime = 32`)
          await playing(app)
          const { ran, left, away, framesAway, jump, sinceReturn } = await leave(app, how, sound, sound)
          report(`Filme, ${sound ? 'com' : 'sem'} som, ${how}`, { left, away, ran, framesAway, jump, sinceReturn })
          expect(Math.abs(ran - (sound ? away : 0))).toBeLessThan(CLOCK_S)
          // Nem recomeça, nem salta: da volta em diante só anda o tempo que passou.
          expect(jump).toBeGreaterThanOrEqual(0)
          expect(jump - sinceReturn).toBeLessThan(CLOCK_S)
        }
      } finally {
        await app.close()
      }
    })
  }
})
