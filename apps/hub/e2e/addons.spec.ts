import { spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, type Page } from '@playwright/test'
import { test } from './coverage'
import { startRealBackend, type RealBackend } from './realBackend'

// ADD-14: o caminho inteiro de um addon no Hub contra o servidor real, com um
// addon sintético na origem local: instalar, fileira, ficha e tocar. Addon é
// entrada não confiável: o que responde lixo não pode levar os outros junto.
let backend: RealBackend
let dashAvailable = false

const movie = { id: 'tt1234567', type: 'movie', name: 'Lua Sintética' }
const manifest = (id: string, name: string) => ({
  id,
  version: '1.0.0',
  name,
  description: 'Addon de teste',
  resources: ['catalog', 'meta', 'stream'],
  types: ['movie'],
  catalogs: [{ id: 'filmes', type: 'movie', name: `Fileira ${name}` }],
})

const KID = '00112233445566778899aabbccddeeff'
// Sorteada a cada execução: nenhuma chave fica escrita no repositório.
const KEY = randomBytes(16).toString('hex')

/** ADD-18: MP4 fragmentado cifrado (cenc) e o MPD que aponta para ele. */
function writeClearKeyDash(mediaDir: string): boolean {
  const dir = join(mediaDir, 'dash')
  mkdirSync(dir)
  const file = join(dir, 'video.mp4')
  const made = spawnSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y',
    '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25', '-t', '6',
    '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-profile:v', 'baseline', '-g', '25',
    '-encryption_scheme', 'cenc-aes-ctr', '-encryption_key', KEY, '-encryption_kid', KID,
    '-movflags', '+frag_keyframe+empty_moov+default_base_moof+global_sidx', file])
  if (made.status !== 0) return false
  const data = readFileSync(file)
  if (!data.includes('tenc')) throw new Error('o ffmpeg gerou o vídeo sem cifra')
  // O MPD aponta a inicialização (até o sidx) e o índice (o próprio sidx).
  let offset = 0
  while (data.toString('latin1', offset + 4, offset + 8) !== 'sidx') offset += data.readUInt32BE(offset)
  const end = offset + data.readUInt32BE(offset)
  const uuid = KID.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5')
  writeFileSync(join(dir, 'video.mpd'), `<?xml version="1.0" encoding="UTF-8"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" xmlns:cenc="urn:mpeg:cenc:2013" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011" type="static" mediaPresentationDuration="PT6S" minBufferTime="PT1S">
  <Period><AdaptationSet mimeType="video/mp4" contentType="video" segmentAlignment="true" startWithSAP="1">
    <ContentProtection schemeIdUri="urn:mpeg:dash:mp4protection:2011" value="cenc" cenc:default_KID="${uuid}"/>
    <ContentProtection schemeIdUri="urn:uuid:e2719d58-a985-b3c9-781a-b030af78d30e" value="ClearKey1.0"/>
    <Representation id="v" codecs="avc1.42c00d" width="320" height="180" frameRate="25" bandwidth="200000">
      <BaseURL>video.mp4</BaseURL>
      <SegmentBase indexRange="${offset}-${end - 1}"><Initialization range="0-${offset - 1}"/></SegmentBase>
    </Representation>
  </AdaptationSet></Period>
</MPD>
`)
  return true
}

test.describe.configure({ mode: 'serial' })

test.beforeAll(async () => {
  backend = await startRealBackend({
    addonFiles: origin => ({
      'bom/manifest.json': manifest('org.invalid.bom', 'Cinema Bom'),
      'bom/catalog/movie/filmes.json': { metas: [movie] },
      'bom/meta/movie/tt1234567.json': { meta: { ...movie, description: 'Sinopse que veio do addon.' } },
      'bom/stream/movie/tt1234567.json': {
        streams: [
          { name: 'Fonte Local', title: '1080p', url: `${origin}/movie/clip.mp4` },
          { name: 'Fonte Cifrada', url: `${origin}/dash/video.mpd`, behaviorHints: { clearKeys: { [KID]: KEY } } },
        ],
      },
      // Manifesto certo e o resto quebrado: JSON cortado e tipos trocados.
      'ruim/manifest.json': manifest('org.invalid.ruim', 'Cinema Ruim'),
      'ruim/catalog/movie/filmes.json': '{"metas": [',
      'ruim/meta/movie/tt1234567.json': { meta: ['x'] },
      'ruim/stream/movie/tt1234567.json': { streams: [{ url: 'javascript:alert(1)' }, 7, null] },
      'lixo/manifest.json': '<html>não é manifesto</html>',
    }),
  })
  dashAvailable = backend.mediaAvailable && writeClearKeyDash(join(backend.root, 'media'))
})

test.afterAll(async () => {
  await backend?.close()
})

test.afterEach(async ({ page: _page }, testInfo) => {
  if (testInfo.status !== testInfo.expectedStatus) {
    await testInfo.attach('control-room.log', { body: backend.serverLog(), contentType: 'text/plain' })
  }
})

async function install(page: Page, folder: string) {
  await page.goto(`${backend.baseUrl}/app/#/addons`)
  await page.getByLabel('URL do addon').fill(`${backend.originUrl}/${folder}/manifest.json`)
  await page.getByRole('button', { name: 'Instalar', exact: true }).click()
}

test('endereço que não é manifesto é recusado com aviso e nada é instalado', async ({ page }) => {
  await install(page, 'lixo')
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByText('Nenhum addon instalado')).toBeVisible()
})

test('addon instalado aparece na lista, vira fileira, abre a ficha e toca', async ({ page }) => {
  test.skip(!backend.mediaAvailable, 'sem ffmpeg para gerar a mídia')
  await install(page, 'bom')
  await expect(page.getByText('Addon instalado.')).toBeVisible()
  await expect(page.getByRole('list', { name: 'Addons instalados' })).toContainText('Cinema Bom')

  await page.goto(`${backend.baseUrl}/app/#/cinema`)
  const shelf = page.getByRole('region', { name: 'Dos seus addons' })
  await expect(shelf).toContainText('Fileira Cinema Bom')
  await shelf.getByRole('button', { name: 'Abrir Lua Sintética' }).click()

  const details = page.getByRole('dialog', { name: 'Detalhes de Lua Sintética' })
  await expect(details).toContainText('Sinopse que veio do addon.')
  await details.getByRole('button', { name: /Assistir Fonte Local/ }).click()
  await expect.poll(
    () => page.evaluate(() => document.querySelector('video')?.currentTime ?? 0),
    { timeout: 20_000 },
  ).toBeGreaterThan(0.5)
  expect(backend.originRequests()).toContain('GET /movie/clip.mp4')
})

test('DASH com ClearKey toca com a chave que veio do addon', async ({ page }) => {
  test.skip(!dashAvailable, 'sem ffmpeg para gerar o DASH cifrado')
  const frames = () => page.evaluate(() => {
    const video = document.querySelector('video')
    return video ? { time: video.currentTime, width: video.videoWidth } : { time: 0, width: 0 }
  })
  await page.goto(`${backend.baseUrl}/app/#/cinema`)
  await page.getByRole('region', { name: 'Dos seus addons' }).getByRole('button', { name: 'Abrir Lua Sintética' }).click()
  await page.getByRole('dialog', { name: 'Detalhes de Lua Sintética' }).getByRole('button', { name: 'Assistir Fonte Cifrada' }).click()
  await expect.poll(async () => (await frames()).time, { timeout: 20_000 }).toBeGreaterThan(0.5)
  expect((await frames()).width).toBe(320)
  // A chave não pode aparecer no log do servidor.
  expect(backend.serverLog()).not.toContain(KEY)
})

test('addon que responde lixo não derruba o servidor nem a fileira do outro', async ({ page }) => {
  await install(page, 'ruim')
  await expect(page.getByText('Addon instalado.')).toBeVisible()

  await page.goto(`${backend.baseUrl}/app/#/cinema`)
  const shelf = page.getByRole('region', { name: 'Dos seus addons' })
  // ADD-24: a fileira que faltou diz de quem é e o motivo, sem a URL.
  await expect(shelf.getByRole('status')).toHaveText('Cinema Ruim: respondeu com erro')
  await shelf.getByRole('button', { name: 'Abrir Lua Sintética' }).click()
  const details = page.getByRole('dialog', { name: 'Detalhes de Lua Sintética' })
  // O addon ruim também responde por este título; a fonte inválida some.
  await expect(details.getByRole('button', { name: /^Assistir / })).toHaveCount(2)
  expect(backend.originRequests()).toContain('GET /ruim/stream/movie/tt1234567.json')
  expect((await page.request.get(`${backend.baseUrl}/api/state`)).status()).toBe(200)
})

test('addon enviado pelo código chega à TV e o Hub mostra que ela instalou', async ({ page }) => {
  // O teste faz o papel da TV; o cookie da PWA vale nas chamadas dela.
  await page.goto(`${backend.baseUrl}/app/`)
  const tv = async (path: string, data: object = {}) =>
    (await page.request.post(`${backend.baseUrl}/api/addons/pair${path}`, { data })).json()
  const { code, ticket } = await tv('')

  // O endereço do QR abre a tela certa com o código no campo.
  await page.goto(`${backend.baseUrl}/app/#/addon-code/${code}`)
  const form = page.getByRole('form', { name: 'Enviar addon para a TV' })
  await expect(form.getByLabel('Código da TV')).toHaveValue(code)
  await expect(form.getByLabel('Endereço para enviar')).toBeInViewport()
  const send = async (folder: string) => {
    await form.getByLabel('Endereço para enviar').fill(`${backend.originUrl}/${folder}/manifest.json`)
    await form.getByRole('button', { name: 'Enviar para a TV' }).click()
  }
  // Manifesto ruim não gasta o código.
  await send('lixo')
  await expect(form.getByRole('alert')).toBeVisible()
  expect((await tv('/status', { ticket })).status).toBe('waiting')

  await send('bom')
  await expect(form.getByRole('status')).toContainText('Cinema Bom conferido e enviado')
  expect((await tv('/status', { ticket })).url).toBe(`${backend.originUrl}/bom/manifest.json`)
  await tv('/finish', { ticket, installed: true })
  await expect(form.getByRole('status')).toContainText('Cinema Bom foi instalado na TV.')
  expect(backend.serverLog()).not.toContain(code)
})
