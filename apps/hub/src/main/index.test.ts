import { EventEmitter } from 'node:events'
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { Readable } from 'node:stream'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { IPC_UNTRUSTED_ORIGIN, TRUSTED_IPC_CHANNELS } from './securityPolicy'

const origin = 'http://127.0.0.1:8472/app/'
const media = 'https://media.invalid/a'
const bounds = { x: 1, y: 2, width: 1200, height: 720 }
class WindowFake extends EventEmitter {
  static getAllWindows = () => windows
  webContents = Object.assign(new EventEmitter(), { send: vi.fn(), setWindowOpenHandler: vi.fn() })
  show = vi.fn()
  hide = vi.fn()
  focus = vi.fn()
  minimize = vi.fn()
  close = vi.fn()
  restore = vi.fn()
  maximize = vi.fn(() => { this.maximized = true })
  unmaximize = vi.fn(() => { this.maximized = false })
  maximized = false
  isMaximized = () => this.maximized
  isFullScreen = () => false
  isDestroyed = () => false
  isVisible = () => false
  isMinimized = vi.fn(() => false)
  getNormalBounds = () => bounds
  loadURL = vi.fn().mockResolvedValue(undefined)
  loadFile = vi.fn().mockResolvedValue(undefined)
  constructor(public options: Record<string, unknown>) {
    super()
    windows.push(this)
  }
}

class Child extends EventEmitter {
  pid = 123456
  signalCode = null
  exitCode = null
  stdout = new EventEmitter()
  stderr = new EventEmitter()
  kill = vi.fn()
  unref = vi.fn()
}
const windows: WindowFake[] = []
const children: Child[] = []
const startChild = (_file: string, _args: string[], _options: any) => {
  const child = new Child()
  children.push(child)
  return child
}
const spawn = vi.fn(startChild)
const handlers = new Map<string, (...args: any[]) => any>()
const handle = vi.fn()
const request = vi.fn()
const backend = vi.fn()
const openExternal = vi.fn().mockResolvedValue(undefined)
const menu = vi.fn(items => items)
const permission = vi.fn()
const check = vi.fn()
const headers = vi.fn()
const beforeRequest = vi.fn()
const showMessageBox = vi.fn()
const clearStorageData = vi.fn().mockResolvedValue(undefined)
const notify = vi.fn()
const privileged = vi.fn()
const profile = () => join(home, 'window-preferences.json')
let home: string
const app = Object.assign(new EventEmitter(), {
  isPackaged: false, getVersion: () => '1.0.0', getPath: () => home,
  setName: vi.fn(), commandLine: { appendSwitch: vi.fn() },
  isReady: () => true, whenReady: () => Promise.resolve(),
  requestSingleInstanceLock: vi.fn(() => true), quit: vi.fn(), exit: vi.fn(),
  setAsDefaultProtocolClient: vi.fn(), setDesktopName: vi.fn(),
})

vi.mock('electron', () => ({
  app, BrowserWindow: WindowFake, nativeTheme: {},
  protocol: { registerSchemesAsPrivileged: privileged },
  Notification: class { static isSupported = () => true; show = notify },
  screen: { getPrimaryDisplay: () => ({ workArea: bounds }), getAllDisplays: () => [{ workArea: bounds }] },
  nativeImage: { createFromPath: () => ({ isEmpty: () => false, resize: () => ({}) }) },
  Tray: class extends EventEmitter { setToolTip = vi.fn(); setContextMenu = vi.fn() },
  Menu: { buildFromTemplate: menu },
  ipcMain: { handle: (channel: string, listener: any) => {
    if (handlers.has(channel)) throw Error(channel)
    handlers.set(channel, listener)
  } },
  dialog: { showMessageBox }, shell: { openExternal }, net: { fetch: backend, request },
  session: { defaultSession: {
    protocol: { handle }, clearStorageData, webRequest: { onHeadersReceived: headers, onBeforeRequest: beforeRequest },
    setPermissionCheckHandler: check, setPermissionRequestHandler: permission,
  } },
}))
const { cpSync } = vi.hoisted(() => ({ cpSync: vi.fn() }))
let ffmpegHelp = '-readrate speed'
const execFile = vi.fn((_file: string, args: string[], _options: any, done?: (error: null, stdout: string) => void) => {
  if (args.includes('long')) done?.(null, ffmpegHelp)
})
vi.mock('child_process', () => ({ spawn, execFile }))
vi.mock('fs', async importOriginal => ({
  ...await importOriginal<typeof import('fs')>(),
  existsSync: () => true, cpSync,
}))
vi.mock('./events', () => ({ BOOT_ID: 'boot', emitEvent: vi.fn(), setEventsRoot: vi.fn() }))
const update = vi.fn()
const checkUpdates = vi.fn()
vi.mock('./updates', () => ({
  releases: 'https://updates.invalid',
  Updates: class {
    state = { enabled: true, version: '2.0.0' }
    check = checkUpdates
    request = update
  },
}))

const event = { sender: { getURL: () => origin } }
const invoke = async (name: string, ...args: unknown[]) => handlers.get(name)!(event, ...args)
const state = { ok: true, web_app: true, api_version: 2, capabilities: ['scoped_job_control'] }
const signals = ['SIGINT', 'SIGHUP', 'SIGTERM', 'exit'] as const
const argv = process.argv
const resources = Object.getOwnPropertyDescriptor(process, 'resourcesPath')
const listeners = new Set<unknown>()
beforeEach(() => {
  vi.resetModules()
  process.argv = ['hub']
  vi.clearAllMocks()
  vi.useFakeTimers()
  home = mkdtempSync(join(tmpdir(), 'hub-main-'))
  Object.defineProperty(process, 'resourcesPath', { configurable: true, value: home })
  vi.stubEnv('IPTV_CONTROL_TOKEN', undefined)
  vi.stubEnv('ELECTRON_RENDERER_URL', undefined)
  vi.stubEnv('STREAMWORKS_CLOSE_TO_TRAY', '0')
  vi.stubEnv('FLATPAK_ID', undefined)
  vi.stubEnv('STREAMWORKS_BACKEND_URL', undefined)
  vi.stubEnv('PYTHONPATH', 'ignorar')
  vi.stubEnv('XDG_CACHE_HOME', home)
  for (const signal of signals) for (const listener of process.listeners(signal)) listeners.add(listener)
  vi.spyOn(process, 'kill').mockReturnValue(true)
  for (const level of ['log', 'warn', 'info', 'error'] as const) vi.spyOn(console, level).mockImplementation(() => {})
  backend.mockImplementation(async () => Response.json(state))
  request.mockReset()
  showMessageBox.mockReset()
  spawn.mockReset().mockImplementation(startChild)
  app.isPackaged = false
})
afterEach(() => {
  process.argv = argv
  for (const signal of signals) {
    for (const listener of process.listeners(signal)) {
      if (!listeners.has(listener)) process.removeListener(signal, listener)
    }
  }
  listeners.clear()
  if (resources) Object.defineProperty(process, 'resourcesPath', resources)
  else Reflect.deleteProperty(process, 'resourcesPath')
  app.removeAllListeners()
  handlers.clear()
  windows.length = children.length = 0
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllEnvs()
  rmSync(home, { recursive: true, force: true })
})
/** O Flatpak escolhe a porta com um soquete de verdade, fora do relógio falso. */
const realImmediate = setImmediate
async function childAt(index: number) {
  for (let turn = 0; turn < 500 && !children[index]; turn += 1) await new Promise(done => realImmediate(done))
  return { child: children[index], port: Number(spawn.mock.calls[index][1].at(-1)) }
}
async function boot() {
  await import('./index')
  await vi.advanceTimersByTimeAsync(0)
  return windows[0]
}

it('registra cada canal uma vez e rejeita um frame externo mesmo em janela confiável', async () => {
  await boot()
  expect([...handlers.keys()].sort()).toEqual([...TRUSTED_IPC_CHANNELS].sort())
  for (const channel of TRUSTED_IPC_CHANNELS) {
    expect(() => handlers.get(channel)!({ ...event, senderFrame: { url: media } }, null))
      .toThrow(`${IPC_UNTRUSTED_ORIGIN}: ${channel}`)
  }
  expect(openExternal).not.toHaveBeenCalled()
  expect(children).toHaveLength(1)
  expect(privileged).toHaveBeenCalledBefore(handle)
  expect(handle).toHaveBeenCalledBefore(spawn)
  expect(spawn).toHaveBeenCalledBefore(menu)
})

it('preserva isolamento, CSP e permissão de escrita restrita à PWA', async () => {
  const win = await boot()
  expect(win.options.webPreferences).toMatchObject({
    preload: expect.stringMatching(/index\.cjs$/), sandbox: true,
    nodeIntegration: false, contextIsolation: true, webSecurity: true,
  })
  expect(clearStorageData).toHaveBeenCalledWith({ storages: ['serviceworkers', 'cachestorage'] })
  expect(win.loadURL).toHaveBeenCalledWith(origin)
  win.emit('ready-to-show')
  expect(win.show).toHaveBeenCalled()
  const callback = vi.fn()
  headers.mock.calls[0][0]({ responseHeaders: { Keep: ['ok'] } }, callback)
  expect(callback.mock.calls[0][0].responseHeaders).toMatchObject({
    Keep: ['ok'], 'Content-Security-Policy': [expect.stringContaining("script-src 'self';")],
  })
  expect(check.mock.calls[0][0](event.sender, 'clipboard-sanitized-write', '')).toBe(true)
  permission.mock.calls[0][0](event.sender, 'clipboard-read', callback)
  expect(callback).toHaveBeenLastCalledWith(false)
  const preventDefault = vi.fn()
  win.webContents.emit('will-navigate', { preventDefault }, origin)
  expect(preventDefault).not.toHaveBeenCalled()
  win.webContents.emit('will-navigate', { preventDefault }, media + '?private=1')
  expect(preventDefault).toHaveBeenCalled()
  expect((await invoke('logs:get')).at(-1).text).toBe('navegação bloqueada: ' + media)
  expect(win.webContents.setWindowOpenHandler.mock.calls[0][0]({ url: media })).toEqual({ action: 'deny' })
  expect(openExternal).toHaveBeenCalledWith(media)
})

it('persiste a geometria e a bandeja e só permite fechar de verdade ao sair', async () => {
  const win = await boot()
  expect(await invoke('window:get-preferences')).toEqual({ minimizeToTray: false, trayAvailable: true })
  await expect(invoke('window:set-minimize-to-tray', 1)).rejects.toThrow('inválida')
  expect(await invoke('window:set-minimize-to-tray', true)).toMatchObject({ minimizeToTray: true })
  expect(await invoke('window:toggle-maximize')).toEqual({ maximized: true })
  win.emit('resize')
  win.emit('move')
  await vi.advanceTimersByTimeAsync(500)
  expect(JSON.parse(readFileSync(profile(), 'utf8'))).toEqual({ bounds, maximized: true, minimizeToTray: true })
  expect(await invoke('window:toggle-maximize')).toEqual({ maximized: false })
  await invoke('window:minimize')
  await invoke('window:close')
  expect(win.minimize).toHaveBeenCalled()
  expect(win.close).toHaveBeenCalled()
  const preventDefault = vi.fn()
  win.emit('minimize', { preventDefault })
  win.emit('close', { preventDefault })
  expect(win.hide).toHaveBeenCalledTimes(2)
  const items = menu.mock.calls[0][0]
  win.isMinimized.mockReturnValue(true)
  items[0].click()
  expect(win.restore).toHaveBeenCalled()
  items[1].click()
  expect(win.hide).toHaveBeenCalledTimes(3)
  items[3].click()
  expect(app.quit).toHaveBeenCalled()
  win.emit('close', { preventDefault })
  expect(preventDefault).toHaveBeenCalledTimes(2)
})

it('janela escondida logo depois de abrir não reaparece sozinha', async () => {
  const win = await boot()
  win.emit('ready-to-show')
  expect(win.show).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(12_000)
  expect(win.show).toHaveBeenCalledTimes(1)
})

it('janela aberta pela segunda instância e escondida antes de carregar não reaparece', async () => {
  const win = await boot()
  app.emit('second-instance', {}, ['hub'])
  expect(win.show).toHaveBeenCalledTimes(1)
  win.emit('show')
  win.emit('ready-to-show')
  await vi.advanceTimersByTimeAsync(12_000)
  expect(win.show).toHaveBeenCalledTimes(1)
})

it('entrega links apenas uma vez e só abre HTTP(S) no shell', async () => {
  const win = await boot()
  const link = 'streamworks://addon?url=' + encodeURIComponent(media)
  app.emit('second-instance', {}, ['hub', link])
  expect(win.webContents.send).toHaveBeenCalledWith('addon:link')
  expect(await invoke('addon:take-link')).toBe(media)
  expect(await invoke('addon:take-link')).toBeNull()
  const preventDefault = vi.fn()
  app.emit('open-url', { preventDefault }, link)
  expect(preventDefault).toHaveBeenCalled()
  expect(await invoke('addon:take-link')).toBe(media)
  expect(await invoke('shell:open', 'file:///x')).toEqual({ ok: false, error: 'URL externa bloqueada' })
  expect(openExternal).not.toHaveBeenCalled()
  expect(await invoke('shell:open', media)).toEqual({ ok: true })
  expect(openExternal).toHaveBeenCalledWith(media)
})

it('recusa protocolo local antes de executar mpv e devolve falha de spawn', async () => {
  await boot()
  expect(await invoke('mpv:check')).toEqual({ available: true })
  expect(await invoke('mpv:play', 'file:///x')).toMatchObject({ ok: false })
  expect(children).toHaveLength(1)
  expect(await invoke('mpv:play', media, 'Canal')).toEqual({ ok: true })
  expect(spawn).toHaveBeenLastCalledWith('/usr/bin/mpv', expect.arrayContaining(['--title=Canal', media]), {
    detached: true, stdio: 'ignore',
  })
  expect(children[1].unref).toHaveBeenCalled()
  // ADD-21: o renderer sabe quando a janela do mpv fecha, ou quando nem abre.
  const { send } = windows.at(-1)!.webContents
  children[1].emit('exit', 0)
  expect(send).toHaveBeenLastCalledWith('mpv:closed', media)
  await invoke('mpv:play', media, 'Canal')
  send.mockClear()
  children.at(-1)!.emit('error', new Error('ENOENT'))
  expect(send).toHaveBeenCalledWith('mpv:closed', media)
  spawn.mockImplementationOnce(() => { throw Error('EACCES') })
  expect(await invoke('mpv:play', media, 'Canal')).toEqual({ ok: false, error: 'EACCES' })
})

it.skipIf(process.platform !== 'linux')('copia o runtime no perfil e não executa ações de atualização desconhecidas', async () => {
  app.isPackaged = true
  await boot()
  expect(spawn.mock.calls[0][2].cwd).toBe(join(home, 'workspace'))
  // A atualização traz a lista nova sem trocar a que a pessoa editou.
  expect(cpSync).toHaveBeenCalledWith(expect.any(String), join(home, 'workspace', 'config'), { recursive: true, force: false })
  expect(app.setAsDefaultProtocolClient).toHaveBeenCalledWith('streamworks')
  expect(app.setDesktopName).toHaveBeenCalledWith('streamworks.desktop')
  expect(await invoke('updates:request', null)).toMatchObject({ enabled: true })
  expect(update).not.toHaveBeenCalled()
  await invoke('updates:request', 'release')
  expect(openExternal).toHaveBeenCalledWith('https://updates.invalid/tag/v2.0.0')
  await invoke('updates:request', 'install')
  expect(update).toHaveBeenCalledWith('install')
  await vi.advanceTimersByTimeAsync(30000)
  expect(checkUpdates).toHaveBeenCalledOnce()
})

it.skipIf(process.platform !== 'linux')('no Flatpak, deixa bandeja, esquema e atualização para o sistema', async () => {
  app.isPackaged = true
  vi.stubEnv('FLATPAK_ID', 'br.com.bebitterbebetter.streamworks')
  await import('./index')
  await childAt(0)
  await vi.advanceTimersByTimeAsync(0)
  expect(app.setDesktopName).toHaveBeenCalledWith('br.com.bebitterbebetter.streamworks.desktop')
  expect(menu).not.toHaveBeenCalled()
  expect(app.setAsDefaultProtocolClient).not.toHaveBeenCalled()
  const own = { sender: { getURL: () => `${process.env.STREAMWORKS_BACKEND_URL}/app/` } }
  expect(await handlers.get('updates:request')!(own, 'status')).toBeNull()
  expect(await handlers.get('window:get-preferences')!(own)).toEqual({ minimizeToTray: false, trayAvailable: false, flatpak: true })
  // A página da porta comum seria a de outra instalação.
  await expect(invoke('window:get-preferences')).rejects.toThrow(IPC_UNTRUSTED_ORIGIN)
  // Temporários em disco, e o token de controle continua chegando ao backend.
  const { env } = spawn.mock.calls[0][2]
  expect(env.TMPDIR).toBe(join(home, 'streamworks-tmp'))
  expect(env.IPTV_CONTROL_TOKEN).toBeTruthy()
})

const flatpakBoot = async () => {
  app.isPackaged = true
  vi.stubEnv('FLATPAK_ID', 'br.com.bebitterbebetter.streamworks')
  await import('./index')
}
/** Tudo que saiu do Hub por HTTP: sondas do processo principal e páginas. */
const contacted = () => [
  ...backend.mock.calls.map(([url]) => String(url)),
  ...windows.flatMap(win => win.loadURL.mock.calls.map(([url]) => String(url))),
]

it.skipIf(process.platform !== 'linux')('no Flatpak, ignora o Hub nativo da 8472 e só confia no backend que abriu', async () => {
  // O backend nativo está no ar e é compatível: `backend` responde a tudo.
  await flatpakBoot()
  const { child, port } = await childAt(0)
  expect(port).not.toBe(8472)
  await vi.advanceTimersByTimeAsync(900)
  expect(contacted()).toEqual([])
  child.stdout.emit('data', `http://127.0.0.1:${port}/\n`)
  await vi.advanceTimersByTimeAsync(600)
  expect(windows[0].loadURL).toHaveBeenCalledWith(`http://127.0.0.1:${port}/app/`)
  expect(process.env.STREAMWORKS_BACKEND_URL).toBe(`http://127.0.0.1:${port}`)
  expect(contacted().filter(url => !url.startsWith(`http://127.0.0.1:${port}/`))).toEqual([])
  expect(windows[0].loadFile).not.toHaveBeenCalled()
  expect(showMessageBox).not.toHaveBeenCalled()
})

it.skipIf(process.platform !== 'linux')('no Flatpak, porta que não pode ser guardada não leva à 8472', async () => {
  // Uma pasta no lugar do arquivo: ler e gravar falham.
  mkdirSync(join(home, 'backend-port'))
  await flatpakBoot()
  const { child, port } = await childAt(0)
  child.stdout.emit('data', `http://127.0.0.1:${port}/\n`)
  await vi.advanceTimersByTimeAsync(600)
  expect(port).not.toBe(8472)
  expect(windows[0].loadURL).toHaveBeenCalledWith(`http://127.0.0.1:${port}/app/`)
  expect(contacted().filter(url => !url.startsWith(`http://127.0.0.1:${port}/`))).toEqual([])
})

it.skipIf(process.platform !== 'linux')('no Flatpak, porta sempre tomada mostra o erro e tenta de novo sem falar com ninguém', async () => {
  let answer = (_choice: { response: number }) => {}
  showMessageBox.mockImplementation(() => new Promise(done => { answer = done }))
  await flatpakBoot()
  // Cada tentativa perde a porta para outro programa, por mais de 30 s.
  let lost = 0
  for (let step = 0; step < 60 && !showMessageBox.mock.calls.length; step += 1) {
    await new Promise(done => realImmediate(done))
    if (children[lost]) {
      children[lost].stderr.emit('data', '[error] porta em uso (Address already in use)')
      children[lost].emit('exit', 98)
      children[lost].emit('close', 98)
      lost += 1
    }
    await vi.advanceTimersByTimeAsync(1000)
  }
  expect(lost).toBeGreaterThan(2)
  expect(showMessageBox).toHaveBeenCalledWith(windows[0], expect.objectContaining({
    message: 'O servidor local do Hub não iniciou.', buttons: ['Tentar de novo', 'Sair'],
  }))
  expect(contacted()).toEqual([])
  expect(windows[0].loadFile).not.toHaveBeenCalled()

  answer({ response: 0 })
  await vi.advanceTimersByTimeAsync(10_000)
  const retry = await childAt(lost)
  retry.child.stdout.emit('data', `http://127.0.0.1:${retry.port}/\n`)
  await vi.advanceTimersByTimeAsync(600)
  expect(windows[0].loadURL).toHaveBeenCalledWith(`http://127.0.0.1:${retry.port}/app/`)
  expect(contacted().some(url => url.includes(':8472'))).toBe(false)
})

/** O que o Hub decide sobre um pedido da página, sem fazê-lo. */
const cancelled = (url: string) => {
  const callback = vi.fn()
  beforeRequest.mock.calls[0][1]({ url }, callback)
  return callback.mock.calls[0][0].cancel as boolean
}

it.skipIf(process.platform !== 'linux')('no Flatpak, a saída atrasada de um filho encerrado não autoriza a porta', async () => {
  await flatpakBoot()
  const first = await childAt(0)
  const late = `http://127.0.0.1:${first.port}/\n`
  first.child.emit('exit', 1)
  first.child.stdout.emit('data', late)
  await vi.advanceTimersByTimeAsync(900)
  expect(contacted()).toEqual([])
  expect(cancelled(late.trim())).toBe(true)
  first.child.emit('close', 1)
  await vi.advanceTimersByTimeAsync(750)
  // O filho novo já existe, na mesma porta, e ainda não a abriu.
  const second = await childAt(1)
  expect(second.port).toBe(first.port)
  first.child.stdout.emit('data', late)
  await vi.advanceTimersByTimeAsync(900)
  expect(contacted()).toEqual([])
  expect(cancelled(late.trim())).toBe(true)
  second.child.stdout.emit('data', late)
  await vi.advanceTimersByTimeAsync(600)
  expect(windows[0].loadURL).toHaveBeenCalledWith(`${late.trim()}app/`)
  // `close` sozinho também revoga.
  second.child.emit('close', 1)
  expect(cancelled(late.trim())).toBe(true)
})

it.skipIf(process.platform !== 'linux')('no Flatpak, reconhece a confirmação partida e ignora linha sem fim', async () => {
  await flatpakBoot()
  const { child, port } = await childAt(0)
  const url = `http://127.0.0.1:${port}/`
  child.stdout.emit('data', 'x'.repeat(10_000) + url)
  child.stdout.emit('data', '\n')
  await vi.advanceTimersByTimeAsync(900)
  expect(contacted()).toEqual([])
  child.stdout.emit('data', `[info] início\n${url.slice(0, 12)}`)
  await vi.advanceTimersByTimeAsync(300)
  expect(contacted()).toEqual([])
  child.stdout.emit('data', url.slice(12))
  child.stdout.emit('data', '\n')
  await vi.advanceTimersByTimeAsync(600)
  expect(windows[0].loadURL).toHaveBeenCalledWith(`${url}app/`)
  expect(showMessageBox).not.toHaveBeenCalled()
})

it.skipIf(process.platform !== 'linux')('no Flatpak, tentar de novo encerra o filho mudo e começa outro', async () => {
  showMessageBox.mockResolvedValueOnce({ response: 0 }).mockImplementation(() => new Promise(() => {}))
  await flatpakBoot()
  const mute = await childAt(0)
  await vi.advanceTimersByTimeAsync(31_000)
  expect(showMessageBox).toHaveBeenCalledOnce()
  expect(process.kill).toHaveBeenCalledWith(-mute.child.pid, 'SIGTERM')
  expect(children).toHaveLength(1)
  mute.child.emit('exit', null)
  mute.child.emit('close', null)
  await vi.advanceTimersByTimeAsync(0)
  const { child, port } = await childAt(1)
  child.stdout.emit('data', `http://127.0.0.1:${port}/\n`)
  await vi.advanceTimersByTimeAsync(600)
  expect(windows[0].loadURL).toHaveBeenCalledWith(`http://127.0.0.1:${port}/app/`)
  expect(showMessageBox).toHaveBeenCalledOnce()
  expect(children).toHaveLength(2)
})

/** Abre a interface no primeiro filho e o derruba; devolve o substituto. */
const replaced = async () => {
  await flatpakBoot()
  const first = await childAt(0)
  first.child.stdout.emit('data', `http://127.0.0.1:${first.port}/\n`)
  await vi.advanceTimersByTimeAsync(600)
  expect(windows[0].loadURL).toHaveBeenCalledOnce()
  first.child.emit('exit', 1)
  first.child.emit('close', 1)
  await vi.advanceTimersByTimeAsync(750)
  return childAt(1)
}

it.skipIf(process.platform !== 'linux')('no Flatpak, substituto mudo depois da abertura leva a um só diálogo e à recuperação', async () => {
  let answer = (_choice: { response: number }) => {}
  showMessageBox.mockImplementation(() => new Promise(done => { answer = done }))
  const mute = await replaced()
  await vi.advanceTimersByTimeAsync(90_000)
  expect(showMessageBox).toHaveBeenCalledOnce()
  expect(showMessageBox.mock.calls[0][1].message).toBe('O servidor local do Hub parou.')
  answer({ response: 0 })
  await vi.advanceTimersByTimeAsync(0)
  expect(process.kill).toHaveBeenCalledWith(-mute.child.pid, 'SIGTERM')
  mute.child.emit('exit', null)
  mute.child.emit('close', null)
  await vi.advanceTimersByTimeAsync(0)
  const third = await childAt(2)
  third.child.stdout.emit('data', `http://127.0.0.1:${third.port}/\n`)
  await vi.advanceTimersByTimeAsync(40_000)
  expect(cancelled(`http://127.0.0.1:${third.port}/api/state`)).toBe(false)
  expect(showMessageBox).toHaveBeenCalledOnce()
  expect(children).toHaveLength(3)
})

it.skipIf(process.platform !== 'linux')('no Flatpak, reinício que confirma no prazo não mostra diálogo nem recarrega', async () => {
  const { child, port } = await replaced()
  child.stdout.emit('data', `http://127.0.0.1:${port}/\n`)
  await vi.advanceTimersByTimeAsync(40_000)
  expect(showMessageBox).not.toHaveBeenCalled()
  expect(windows[0].loadURL).toHaveBeenCalledOnce()
})

it.skipIf(process.platform !== 'linux').each(['force-timeout', 'signal-failed'])('no Flatpak, não começa outro filho enquanto o anterior não sai (%s)', async reason => {
  const answers: ((choice: { response: number }) => void)[] = []
  showMessageBox.mockImplementation(() => new Promise(done => { answers.push(done) }))
  await flatpakBoot()
  const { child } = await childAt(0)
  await vi.advanceTimersByTimeAsync(31_000)
  if (reason === 'signal-failed') {
    vi.mocked(process.kill).mockImplementation(() => { throw Error('EPERM') })
    child.kill.mockReturnValue(false)
  }
  for (const attempt of [1, 2]) {
    answers[attempt - 1]({ response: 0 })
    await vi.advanceTimersByTimeAsync(5000)
    for (let turn = 0; turn < 20; turn += 1) await new Promise(done => realImmediate(done))
    expect(children).toHaveLength(1)
    expect(showMessageBox).toHaveBeenCalledTimes(attempt + 1)
    expect(showMessageBox.mock.calls[attempt][1].detail).toContain('o servidor anterior ainda não encerrou')
  }
  // Sair ainda alcança o filho preso.
  vi.mocked(process.kill).mockClear()
  app.emit('before-quit', { preventDefault: vi.fn() })
  expect(process.kill).toHaveBeenCalledWith(-child.pid, 'SIGTERM')
})

it.skipIf(process.platform !== 'linux')('no Flatpak, filho preso que enfim sai é substituído', async () => {
  showMessageBox.mockResolvedValueOnce({ response: 0 }).mockImplementation(() => new Promise(() => {}))
  await flatpakBoot()
  const { child } = await childAt(0)
  await vi.advanceTimersByTimeAsync(36_000)
  expect(children).toHaveLength(1)
  child.emit('exit', null)
  child.emit('close', null)
  await vi.advanceTimersByTimeAsync(750)
  await childAt(1)
  expect(children).toHaveLength(2)
})

it.skipIf(process.platform !== 'linux')('no Flatpak, filho que saiu sem fechar o pipe não trava a nova tentativa', async () => {
  showMessageBox.mockResolvedValueOnce({ response: 0 }).mockImplementation(() => new Promise(() => {}))
  await flatpakBoot()
  const { child } = await childAt(0)
  Object.assign(child, { exitCode: 1 })
  child.emit('exit', 1)
  await vi.advanceTimersByTimeAsync(31_000)
  await childAt(1)
  expect(children).toHaveLength(2)
})

it.skipIf(process.platform !== 'linux')('no Flatpak, sair do erro encerra o app', async () => {
  showMessageBox.mockResolvedValue({ response: 1 })
  spawn.mockImplementation(() => { throw Error('EACCES') })
  await flatpakBoot()
  for (let turn = 0; turn < 50 && !spawn.mock.calls.length; turn += 1) await new Promise(done => realImmediate(done))
  await vi.advanceTimersByTimeAsync(200)
  expect(showMessageBox.mock.calls[0][1].detail).toContain('EACCES')
  expect(app.quit).toHaveBeenCalled()
  expect(contacted()).toEqual([])
})

it.skipIf(process.platform !== 'linux')('no Flatpak, corta a página quando o backend cai e a leva para a porta nova', async () => {
  await flatpakBoot()
  const first = await childAt(0)
  const old = `http://127.0.0.1:${first.port}/api/state`
  expect(cancelled(old)).toBe(true)
  first.child.stdout.emit('data', `http://127.0.0.1:${first.port}/\n`)
  await vi.advanceTimersByTimeAsync(600)
  expect(cancelled(old)).toBe(false)
  // Um stream em outra porta local continua permitido.
  expect(cancelled('http://127.0.0.1:9000/live.ts')).toBe(false)

  first.child.emit('exit', 1)
  expect(cancelled(old)).toBe(true)
  const taken = createServer()
  await new Promise<void>(done => taken.listen(first.port, '127.0.0.1', done))
  try {
    first.child.emit('close', 1)
    await vi.advanceTimersByTimeAsync(5000)
    const second = await childAt(1)
    expect(second.port).not.toBe(first.port)
    second.child.stdout.emit('data', `http://127.0.0.1:${second.port}/\n`)
    await vi.advanceTimersByTimeAsync(600)
    expect(windows[0].loadURL).toHaveBeenLastCalledWith(`http://127.0.0.1:${second.port}/app/`)
    expect(cancelled(old)).toBe(true)
    expect(cancelled(`http://127.0.0.1:${second.port}/api/state`)).toBe(false)
  } finally {
    taken.close()
  }
})

it.skipIf(process.platform !== 'linux')('segunda abertura durante o início usa a única janela, já com a segurança pronta', async () => {
  await flatpakBoot()
  // A porta ainda está sendo escolhida: nenhum backend foi iniciado.
  expect(children).toHaveLength(0)
  app.emit('second-instance', {}, ['hub'])
  expect(windows).toHaveLength(1)
  expect(windows[0].focus).toHaveBeenCalled()
  for (const guard of [beforeRequest, headers, check, permission]) expect(guard).toHaveBeenCalledOnce()
  const { child, port } = await childAt(0)
  child.stdout.emit('data', `http://127.0.0.1:${port}/\n`)
  await vi.advanceTimersByTimeAsync(600)
  expect(windows).toHaveLength(1)
})

it.each([false, true])('a URL herdada do ambiente não muda o endereço da interface (empacotado: %s)', async packaged => {
  app.isPackaged = packaged
  vi.stubEnv('STREAMWORKS_BACKEND_URL', 'http://127.0.0.1:9999')
  const win = await boot()
  expect(process.env.STREAMWORKS_BACKEND_URL).toBe('http://127.0.0.1:8472')
  expect(win.loadURL).toHaveBeenCalledWith(origin)
  expect(beforeRequest).not.toHaveBeenCalled()
})

it('isola o Python, propaga logs e aguarda o grupo do filho sair', async () => {
  const win = await boot()
  const [file, args, options] = spawn.mock.calls[0]
  expect(file).toBe('python3')
  expect(args).toEqual(['-I', '-u', expect.stringMatching(/control_room_server.py$/), '--host', '127.0.0.1', '--port', '8472'])
  expect(options.detached).toBe(true)
  expect(options.env.PYTHONPATH).toBeUndefined()
  expect(options.env.IPTV_CONTROL_TOKEN === process.env.IPTV_CONTROL_TOKEN).toBe(true)
  expect(notify).toHaveBeenCalledOnce()
  const child = children[0]
  child.stdout.emit('data', 'pronto')
  child.stderr.emit('data', '[warn] teste')
  child.stderr.emit('data', '[error] teste')
  expect(win.webContents.send).toHaveBeenCalledWith('server:log', expect.objectContaining({ text: 'pronto' }))
  const logs = await invoke('logs:get')
  expect(await invoke('logs:clear')).toEqual({ ok: true })
  expect(await invoke('logs:get')).toEqual([])
  expect(logs.map((entry: { level: string }) => entry.level)).toEqual(['info', 'warn', 'error'])
  const preventDefault = vi.fn()
  app.emit('before-quit', { preventDefault })
  expect(preventDefault).toHaveBeenCalled()
  expect(process.kill).toHaveBeenCalledWith(-child.pid, 'SIGTERM')
  expect(app.exit).not.toHaveBeenCalled()
  child.emit('close', 0)
  await vi.advanceTimersByTimeAsync(5000)
  expect(app.exit).toHaveBeenCalledWith(0)
  expect(children).toHaveLength(1)
})

it('reaproveita backend compatível e reinicia após duas falhas seguidas', async () => {
  await boot()
  children[0].stderr.emit('data', 'EADDRINUSE')
  children[0].emit('close', 98)
  await vi.advanceTimersByTimeAsync(5000)
  expect((await invoke('logs:get')).at(-1).text).toContain('reaproveitando')
  backend.mockRejectedValue(Error('offline'))
  await vi.advanceTimersByTimeAsync(10749)
  expect(children).toHaveLength(1)
  await vi.advanceTimersByTimeAsync(1)
  expect(children).toHaveLength(2)
})

it('cai no arquivo local sem API compatível e cancela o reinício ao sair', async () => {
  backend.mockImplementation(async () => Response.json({ ok: true }))
  const win = await boot()
  await vi.advanceTimersByTimeAsync(6100)
  expect(win.loadFile).toHaveBeenCalledWith(expect.stringMatching(/renderer\/index.html$/))
  expect(win.loadURL).not.toHaveBeenCalled()
  children[0].emit('error', Error('ENOENT'))
  children[0].emit('close', 1)
  app.emit('before-quit', {})
  await vi.advanceTimersByTimeAsync(1000)
  expect(children).toHaveLength(1)
})

// O transporte do Electron emite respostas Node, consumidas como Web Streams.
function respond(body: string, type = 'text/plain', statusCode = 200, extra = {}) {
  request.mockImplementationOnce(() => {
    const req = Object.assign(new EventEmitter(), {
      setHeader: vi.fn(), abort: vi.fn(),
      end: () => req.emit('response', Object.assign(Readable.from([Buffer.from(body)]), {
        statusCode, headers: { 'content-type': type, ...extra },
      })),
    })
    return req
  })
}
function redirect(url: string) {
  request.mockImplementationOnce(() => {
    const req = Object.assign(new EventEmitter(), {
      setHeader: vi.fn(), abort: vi.fn(), end: () => req.emit('redirect', 302, 'GET', url),
    })
    return req
  })
}
function stream(url = media, query = '', init?: RequestInit): Promise<Response> {
  return handle.mock.calls[0][1](new Request('iptv://stream?url=' + encodeURIComponent(url) + query, init))
}

it('escolhe a maior banda mesmo quando BANDWIDTH é o primeiro atributo do master', async () => {
  await boot()
  respond('#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=900000\nhigh/list.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=100000\nlow/list.m3u8')
  respond('#EXTM3U\n#EXT-X-TARGETDURATION:6\n0.ts\n1.ts\n2.ts\n#EXT-X-ENDLIST')
  respond('um', 'video/mp2t')
  respond('dois', 'video/mp2t')
  const response = await stream(media, '&mode=hls-ts')
  expect(await response.text()).toBe('umdois')
  expect(request.mock.calls.map(([options]) => options.url)).toEqual([
    media, 'https://media.invalid/high/list.m3u8', 'https://media.invalid/high/1.ts', 'https://media.invalid/high/2.ts',
  ])
})

it('rejeita parâmetros e contextos inválidos antes da rede', async () => {
  await boot()
  expect(await invoke('stream:probe', 'inválida')).toMatchObject({ ok: false, errorCode: 'bad_url' })
  expect((await stream('')).status).toBe(400)
  expect((await stream('file:///a')).status).toBe(400)
  expect((await stream(media, '&context=desconhecido')).status).toBe(403)
  expect((await stream(media, '&mode=hls-transcode&startMs=-1')).status).toBe(400)
  expect(request).not.toHaveBeenCalled()
})

it('mantém o contexto do probe nos redirects e resolve segmentos na origem final', async () => {
  await boot()
  redirect(media + '/novo')
  respond('ok', 'video/mp2t')
  const probe = await invoke('stream:probe', media, { Cookie: 'a=b' })
  expect(probe).toMatchObject({ ok: true, status: 200, finalUrl: media + '/novo', playbackContext: expect.any(String) })
  redirect('https://cdn.invalid/p/list')
  respond('#EXTM3U\na.ts')
  const response = await stream(media, '&context=' + probe.playbackContext)
  expect(response.headers.get('content-type')).toContain('mpegurl')
  const segment = new URL((await response.text()).split('\n')[1])
  expect(segment.searchParams.get('url')).toBe('https://cdn.invalid/p/a.ts')
  expect(segment.searchParams.get('context')).toBe(probe.playbackContext)
  for (const result of request.mock.results) expect(result.value.setHeader).toHaveBeenCalledWith('Cookie', 'a=b')
  expect(request.mock.calls.at(-1)![0].useSessionCookies).toBe(false)
})

it('prefere o HLS confirmado da origem e recusa redirecionamento local', async () => {
  await boot()
  respond('#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\n1.ts')
  expect(await invoke('stream:probe', 'https://media.invalid/live/u/p/12.ts')).toMatchObject({
    ok: true, playbackUrl: 'https://media.invalid/live/u/p/12.m3u8',
  })
  redirect('file:///x')
  expect(await invoke('stream:probe', media)).toMatchObject({ ok: false, errorCode: 'redirect' })
  redirect('file:///x')
  expect((await stream()).status).toBe(502)
})

it('preserva Range e mídia binária mesmo com extensão de manifesto', async () => {
  await boot()
  respond('TS', 'video/mp2t', 206, { 'content-range': 'bytes 2-3/4', 'content-length': '2' })
  const response = await stream(media + '.m3u8', '', { headers: { Range: 'bytes=2-' } })
  expect(response.status).toBe(206)
  expect(response.headers.get('content-range')).toBe('bytes 2-3/4')
  expect(request.mock.results[0].value.setHeader).toHaveBeenCalledWith('Range', 'bytes=2-')
  expect(await response.text()).toBe('TS')
  respond('primeiro bloco')
  expect(await (await stream(media + '.m3u8')).text()).toBe('primeiro bloco')
})

it('lê a duração do diagnóstico e encerra ffmpeg ao cancelar o seek', async () => {
  await boot()
  const metadata = stream(media, '&mode=hls-transcode&metadata=1')
  await vi.advanceTimersByTimeAsync(0)
  children[1].stderr.emit('data', Buffer.from('Duration: 00:01:02.50\n  Stream #0:1(por): Audio: ac3\n  Stream #0:2(eng): Audio: ac3\n'))
  children[1].emit('close', 0)
  expect(await (await metadata).json()).toEqual({
    duration: 62.5, audio: [{ lang: 'por', name: '' }, { lang: 'eng', name: '' }],
  })
  const response = await stream(media, '&mode=hls-transcode&startMs=3750&audio=1')
  expect(spawn.mock.calls[2][1]).toEqual(expect.arrayContaining(['-ss', '3.750', 'libx264', '0:a:1?']))
  expect((await stream(media, '&mode=hls-transcode&audio=x')).status).toBe(400)
  const child = children[2]
  child.stdout.emit('data', Buffer.from('mp4'))
  const reader = response.body!.getReader()
  expect(Buffer.from((await reader.read()).value!).toString()).toBe('mp4')
  await reader.cancel()
  expect(child.kill).toHaveBeenCalledWith('SIGTERM')
  child.stdout.emit('data', Buffer.from('tardio'))
  child.emit('close', 1)
  expect((await invoke('logs:get')).at(-1).text).toContain('exited with code 1')
})

it.each([
  ['FFmpeg 5 ou mais novo', '-readrate speed', ['-reconnect_at_eof', '1', '-readrate', '4']],
  ['FFmpeg 4, sem a opção', '-re read input at native frame rate', ['-reconnect_at_eof', '1', '-ss']],
])('reabre o MPEG-TS ao vivo sem martelar a origem: %s', async (_name, help, expected) => {
  ffmpegHelp = help
  await boot()
  // Com startMs não há diagnóstico antes da conversão.
  await stream('https://media.invalid/live/1.ts', '&mode=hls-transcode&startMs=1')
  await stream('https://media.invalid/live/2.ts', '&mode=hls-transcode&startMs=1')
  await stream('https://media.invalid/lista.m3u8', '&mode=hls-transcode&startMs=1')
  const [first, second, list] = spawn.mock.calls.slice(-3).map(([, args]) => args)
  const at = first.indexOf('-reconnect_at_eof')
  expect(first.slice(at, at + expected.length)).toEqual(expected)
  expect(second).toEqual(expect.arrayContaining(expected))
  expect(list).not.toContain('-reconnect_at_eof')
  expect(list).not.toContain('-readrate')
  // A versão do FFmpeg é lida uma vez só.
  expect(execFile.mock.calls.filter(([, args]) => args.includes('long'))).toHaveLength(1)
})

it('agrupa avisos repetidos e mantém os erros de carga e preload no painel', async () => {
  const win = await boot()
  for (let i = 0; i < 100; i++) {
    win.webContents.emit('console-message', { level: 'warning', message: 'PTS ' + i, sourceId: 'app', lineNumber: 1 })
  }
  win.webContents.emit('console-message', { level: 'error', message: 'decoder', sourceId: 'app', lineNumber: 2 })
  win.webContents.emit('preload-error', {}, 'index.cjs', Error('ausente'))
  win.webContents.emit('did-fail-load', {}, -2, 'offline', origin)
  expect(await invoke('logs:get')).toEqual([
    expect.objectContaining({ level: 'warn', text: expect.stringContaining('PTS 0') }),
    expect.objectContaining({ level: 'warn', text: expect.stringContaining('[100x repetido]') }),
    expect.objectContaining({ level: 'error', text: expect.stringContaining('decoder') }),
    expect.objectContaining({ level: 'error', text: expect.stringContaining('ausente') }),
    expect.objectContaining({ level: 'error', text: expect.stringContaining('offline') }),
  ])
})

it('não sobe serviços numa segunda instância', async () => {
  app.requestSingleInstanceLock.mockReturnValueOnce(false)
  await boot()
  expect(app.quit).toHaveBeenCalledOnce()
  expect(spawn).not.toHaveBeenCalled()
  expect(handle).not.toHaveBeenCalled()
  expect(windows).toHaveLength(0)
})

it('não reaproveita a porta de uma API antiga nem tenta matar o servidor externo', async () => {
  backend.mockImplementation(async () => Response.json({ ok: true, api_version: 1 }))
  await boot()
  children[0].emit('close', 98)
  await vi.advanceTimersByTimeAsync(12000)
  expect(await invoke('logs:get')).toContainEqual(expect.objectContaining({
    level: 'error', text: expect.stringContaining('incompatível'),
  }))
  app.emit('before-quit', {})
  expect(process.kill).not.toHaveBeenCalled()
  expect(children).toHaveLength(1)
})

// Canais sem parâmetros usam só a identidade do remetente. Um argumento
// excedente não pode alterar o destino nem injetar dados no resultado.
it('ignora argumentos excedentes nos comandos sem parâmetros', async () => {
  const win = await boot()
  const extra = { url: media, minimizeToTray: true, maximized: false }
  expect(await invoke('window:get-preferences', extra)).toMatchObject({ minimizeToTray: false })
  expect(await invoke('addon:take-link', extra)).toBeNull()
  expect(await invoke('mpv:check', extra)).toEqual({ available: true })
  expect(await invoke('logs:clear', extra)).toEqual({ ok: true })
  expect(await invoke('logs:get', extra)).toEqual([])
  expect(await invoke('window:toggle-maximize', extra)).toEqual({ maximized: true })
  await invoke('window:minimize', extra)
  await invoke('window:close', extra)
  expect(win.minimize).toHaveBeenCalledWith()
  expect(win.close).toHaveBeenCalledWith()
  expect(openExternal).not.toHaveBeenCalled()
})
