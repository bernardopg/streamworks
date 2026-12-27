import { spawnSync } from 'node:child_process'
import { expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { startLiveOrigin, type LiveMode, type LiveOrigin } from './liveOrigin'
import { startRealBackend, type RealBackend } from './realBackend'

// O canal que cai e volta, do navegador até a origem: mede quanto tempo a tela
// leva para tocar de novo depois que a origem volta.
const hasFfmpeg = spawnSync('ffmpeg', ['-version'], { stdio: 'ignore' }).status === 0

let backend: RealBackend
let origin: LiveOrigin

test.describe.configure({ mode: 'serial' })
test.skip(!hasFfmpeg, 'sem ffmpeg para gerar a mídia')

test.beforeAll(async () => {
  origin = await startLiveOrigin()
  backend = await startRealBackend({
    channels: [
      { id: 'canal-lista.br', name: 'Canal Lista', group: 'Esportes', path: `${origin.url}/lista/index.m3u8` },
      { id: 'canal-fluxo.br', name: 'Canal Fluxo', group: 'Esportes', path: `${origin.url}/fluxo/live.ts` },
      { id: 'canal-duplo.br', name: 'Canal Duplo', group: 'Esportes', path: `${origin.url}/duplo-a/index.m3u8` },
      { id: 'canal-duplo.br', name: 'Canal Duplo', group: 'Esportes', path: `${origin.url}/duplo-b/index.m3u8` },
    ],
  })
})

test.afterAll(async () => {
  await backend?.close()
  await origin?.close()
})

async function watch(page: Page, name: string) {
  await page.goto(`${backend.baseUrl}/app/#/live/esportes`)
  await page.getByRole('button', { name: new RegExp(`Assistir ${name}`) }).first().click()
  await moving(page, 20_000)
  // Vídeo contínuo o bastante para o canal contar como "no ar".
  await page.waitForTimeout(11_500)
}

/** Avanço do vídeo em 300 ms; zero sem vídeo, parado ou logo após um salto. */
async function advance(page: Page): Promise<number> {
  return page.evaluate(async () => {
    const video = document.querySelector('video')
    const from = video?.currentTime ?? 0
    await new Promise(done => setTimeout(done, 300))
    const moved = (document.querySelector('video')?.currentTime ?? 0) - from
    return moved > 0.1 && moved < 1 ? moved : 0
  })
}

async function until(page: Page, playing: boolean, timeout: number): Promise<number> {
  const start = Date.now()
  let streak = 0
  while (streak < 2) {
    if (Date.now() - start > timeout) throw new Error(`o vídeo não ${playing ? 'voltou' : 'parou'} em ${timeout} ms`)
    streak = (await advance(page) > 0) === playing ? streak + 1 : 0
  }
  return Date.now() - start
}
const moving = (page: Page, timeout: number) => until(page, true, timeout)
const still = (page: Page) => until(page, false, 30_000)

for (const [name, channel, mode, limit] of [
  ['Canal Lista', 'lista', 'ended', 7_000],
  ['Canal Lista', 'lista', 'down', 7_000],
  ['Canal Fluxo', 'fluxo', 'ended', 7_000],
  ['Canal Fluxo', 'fluxo', 'down', 7_000],
  ['Canal Fluxo', 'fluxo', 'stall', 15_000],
] as [string, string, LiveMode, number][]) {
  test(`${name} (${mode}): volta sozinho, sem tela de erro`, async ({ page }, info) => {
    test.setTimeout(90_000)
    origin.set(channel, 'on')
    await watch(page, name)
    origin.set(channel, mode)
    const held = await still(page)
    await page.waitForTimeout(5_000)
    await expect(page.getByText('Fonte indisponível')).toHaveCount(0)
    origin.set(channel, 'on')
    const took = await moving(page, 40_000)
    info.annotations.push({ type: 'volta', description: `${took} ms` })
    console.log(`${name} ${mode}: parou após ${held} ms, voltou ${took} ms depois da origem`)
    expect(took).toBeLessThan(limit)
    await expect(page.getByText('Fonte indisponível')).toHaveCount(0)
  })
}

test('com outra fonte no ar, o canal troca sozinho', async ({ page }) => {
  test.setTimeout(90_000)
  await watch(page, 'Canal Duplo')
  const used = origin.requests().filter(path => path.startsWith('/duplo-')).at(-1)!.split('/')[1]
  const other = used === 'duplo-a' ? 'duplo-b' : 'duplo-a'
  const before = origin.requests().length
  origin.set(used, 'down')
  const held = await still(page)
  const took = await moving(page, 40_000)
  // Notar a queda, três tentativas em 2 s e abrir a outra fonte.
  expect(took).toBeLessThan(12_000)
  console.log(`Canal Duplo: parou após ${held} ms, outra fonte em ${took} ms`)
  expect(origin.requests().slice(before).some(path => path.startsWith(`/${other}/seg`))).toBe(true)
  await expect(page.getByText('Fonte indisponível')).toHaveCount(0)
})
