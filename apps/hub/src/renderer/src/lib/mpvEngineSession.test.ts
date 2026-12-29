import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { fetchBackendState, releaseAcestream } from '@/api/client'
import type { BackendStateResponse, MpvState } from '@/types'
import { holdForMpv, MPV_POLL_MS, releaseServerMpv } from './mpvEngineSession'

vi.mock('@/api/client', () => ({ fetchBackendState: vi.fn(), releaseAcestream: vi.fn() }))

const URL_ = 'http://hub.test/api/addons/acestream/s.1.ab/index.m3u8'
const playing: MpvState = { running: true, socket: '', idle: false, path: URL_ }
const state = (mpv: MpvState) => vi.mocked(fetchBackendState).mockResolvedValue({ mpv } as BackendStateResponse)
const polls = (count: number) => vi.advanceTimersByTimeAsync(count * MPV_POLL_MS)

beforeEach(() => { vi.useFakeTimers(); vi.resetAllMocks() })
afterEach(() => { vi.useRealTimers(); Reflect.deleteProperty(window, 'electron') })

it.each<[string, MpvState]>([
  ['fechado', { running: false, socket: '' }],
  ['parado', { ...playing, idle: true }],
  ['tocando outra coisa', { ...playing, path: 'http://outro.test/x' }],
])('na web, encerra quando o mpv do servidor está %s', async (_name, ended) => {
  state(playing)
  holdForMpv(URL_)
  await polls(3)
  state(ended)
  await polls(1)
  // Uma leitura só não basta: o mpv pode estar abrindo.
  expect(releaseAcestream).not.toHaveBeenCalled()
  await polls(1)
  expect(vi.mocked(releaseAcestream).mock.calls).toEqual([[URL_]])
  const asked = vi.mocked(fetchBackendState).mock.calls.length
  await polls(3)
  expect(fetchBackendState).toHaveBeenCalledTimes(asked)
})

it('servidor sem resposta não é mpv fechado', async () => {
  vi.mocked(fetchBackendState).mockRejectedValue(new Error('rede'))
  const release = holdForMpv(URL_)
  await polls(5)
  expect(releaseAcestream).not.toHaveBeenCalled()
  release()
  release()
  expect(releaseAcestream).toHaveBeenCalledTimes(1)
})

it('no desktop, o aviso do mpv encerra uma vez e solta a escuta', () => {
  let closed: (url: string) => void = () => {}
  const off = vi.fn()
  window.electron = { onMpvClosed: (cb: typeof closed) => { closed = cb; return off } } as unknown as Window['electron']
  holdForMpv(URL_)
  closed(URL_)
  closed(URL_)
  expect(releaseAcestream).toHaveBeenCalledTimes(1)
  expect(off).toHaveBeenCalledTimes(1)
  // Desktop sem o aviso: resta encerrar à mão ou pelo prazo do servidor.
  window.electron = {} as Window['electron']
  holdForMpv(URL_)()
  expect(releaseAcestream).toHaveBeenCalledTimes(2)
})

it('na web, a próxima transmissão encerra a anterior uma vez, sem esperar a leitura', async () => {
  state(playing)
  holdForMpv(URL_)
  releaseServerMpv()
  releaseServerMpv()
  expect(vi.mocked(releaseAcestream).mock.calls).toEqual([[URL_]])
  await polls(3)
  expect(fetchBackendState).not.toHaveBeenCalled()
})

it('no desktop, cada mpv tem a própria janela e a anterior continua', () => {
  window.electron = {} as Window['electron']
  holdForMpv(URL_)
  releaseServerMpv()
  expect(releaseAcestream).not.toHaveBeenCalled()
})
