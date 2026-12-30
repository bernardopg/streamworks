import { EventEmitter } from 'node:events'
import { expect, it, vi } from 'vitest'
import { TRUSTED_IPC_CHANNELS } from '../main/securityPolicy'

const expose = vi.fn()
const invoke = vi.fn().mockResolvedValue('resposta')
const ipc = Object.assign(new EventEmitter(), { invoke })
vi.mock('electron', () => ({ contextBridge: { exposeInMainWorld: expose }, ipcRenderer: ipc }))

it('expõe só as duas pontes e encaminha argumentos, respostas e erros sem o evento privilegiado', async () => {
  vi.resetModules()
  expose.mockClear()
  vi.stubEnv('IPTV_CONTROL_TOKEN', 'sintetico')
  vi.stubEnv('STREAMWORKS_BACKEND_URL', 'http://127.0.0.1:18472')
  try {
    await import('./index')
  } finally {
    vi.unstubAllEnvs()
  }
  expect(expose.mock.calls.map(([name]) => name)).toEqual(['electron', 'streamworksUpdates'])
  const [[, api], [, updates]] = expose.mock.calls
  const url = 'https://media.invalid/a'
  const headers = { Referer: url }
  const calls: Record<string, [string, ...unknown[]]> = {
    mpvPlay: ['mpv:play', url, 'Canal', headers, true],
    mpvCheck: ['mpv:check'],
    shellOpen: ['shell:open', url],
    streamProbe: ['stream:probe', url, headers],
    getWindowPreferences: ['window:get-preferences'],
    setMinimizeToTray: ['window:set-minimize-to-tray', false],
    windowMinimize: ['window:minimize'],
    windowToggleMaximize: ['window:toggle-maximize'],
    windowClose: ['window:close'],
    getServerLogs: ['logs:get'],
    clearServerLogs: ['logs:clear'],
    takeAddonLink: ['addon:take-link'],
  }
  expect(Object.keys(api).sort()).toEqual([
    ...Object.keys(calls), 'onServerLog', 'onAddonLink', 'onMpvClosed', 'backendUrl', 'controlToken', 'platform',
  ].sort())
  expect(api.controlToken).toBe('sintetico')
  expect(api.backendUrl).toBe('http://127.0.0.1:18472')
  expect(api.platform).toBe(process.platform)
  expect(Object.keys(updates).sort()).toEqual(['request', 'subscribe'])
  for (const [method, [channel, ...args]] of Object.entries(calls)) {
    await expect(api[method](...args)).resolves.toBe('resposta')
    expect(invoke).toHaveBeenLastCalledWith(channel, ...args)
  }
  await expect(updates.request('status')).resolves.toBe('resposta')
  expect(invoke).toHaveBeenLastCalledWith('updates:request', 'status')
  expect(invoke.mock.calls.map(([channel]) => channel).sort()).toEqual([...TRUSTED_IPC_CHANNELS].sort())
  invoke.mockRejectedValueOnce(new Error('negado'))
  await expect(api.shellOpen(url)).rejects.toThrow('negado')
  for (const [subscribe, channel, args] of [
    [api.onServerLog, 'server:log', [{ text: 'pronto' }]],
    [api.onAddonLink, 'addon:link', []],
    [api.onMpvClosed, 'mpv:closed', ['https://media.invalid/a']],
    [updates.subscribe, 'updates:changed', [{ enabled: true }]],
  ] as const) {
    const listener = vi.fn()
    const unsubscribe = subscribe(listener)
    ipc.emit(channel, { sender: 'privado' }, ...args)
    expect(listener).toHaveBeenCalledWith(...args)
    unsubscribe()
    ipc.emit(channel, {}, ...args)
    expect(listener).toHaveBeenCalledTimes(1)
  }
})

it('expõe token vazio quando o processo não o forneceu', async () => {
  vi.resetModules()
  expose.mockClear()
  vi.stubEnv('IPTV_CONTROL_TOKEN', undefined)
  try {
    await import('./index')
    expect(expose).toHaveBeenCalledWith('electron', expect.objectContaining({ controlToken: '', backendUrl: 'http://127.0.0.1:8472' }))
  } finally {
    vi.unstubAllEnvs()
  }
})
