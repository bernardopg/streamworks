import { act, renderHook } from '@testing-library/react'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { reportRemoteProgress } from '@/api/client'
import { installPlaybackReportFlush } from '@/lib/playbackReport'
import { REMOTE_PROGRESS_INTERVAL_MS, useRemoteProgress } from './useRemoteProgress'

vi.mock('@/api/client', () => ({
  reportRemoteProgress: vi.fn().mockResolvedValue(true),
  isElectron: () => false,
  sendPlaybackEvents: vi.fn().mockResolvedValue(200),
}))

const STREAM = '/api/addons/remote/chave.9.x.y/video.mp4'

function player(url = STREAM) {
  const video = document.createElement('video')
  const state = { currentTime: 0, duration: 600, paused: false, ended: false }
  for (const name of Object.keys(state) as (keyof typeof state)[]) {
    Object.defineProperty(video, name, { configurable: true, get: () => state[name] })
  }
  const urlRef = { current: url }
  const hook = renderHook(({ key }) => useRemoteProgress({ current: video }, urlRef, key), { initialProps: { key: 'a' } })
  const fire = (event: string, change: Partial<typeof state> = {}) => act(() => {
    Object.assign(state, change)
    video.dispatchEvent(new Event(event))
  })
  return { fire, urlRef, ...hook }
}

const sent = () => vi.mocked(reportRemoteProgress).mock.calls.map(([report, keepalive]) => [report.event, report.position, keepalive])

describe('useRemoteProgress', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.mocked(reportRemoteProgress).mockClear()
  })
  afterEach(() => vi.useRealTimers())

  it('avisa ao começar, ao pausar, ao voltar e ao fechar', () => {
    const { fire, unmount } = player()
    fire('playing')
    fire('timeupdate', { currentTime: 40 })
    fire('pause', { currentTime: 41, paused: true })
    fire('playing', { paused: false })
    fire('timeupdate', { currentTime: 90 })
    unmount()
    expect(sent()).toEqual([['start', 0, false], ['pause', 41, false], ['progress', 41, false], ['stop', 90, true]])
    expect(vi.mocked(reportRemoteProgress).mock.calls[0][0]).toEqual({ stream: STREAM, event: 'start', position: 0, duration: 600 })
  })

  it('com o vídeo andando avisa de tempos em tempos, não a cada quadro', () => {
    const { fire } = player()
    fire('playing')
    fire('timeupdate', { currentTime: 1 })
    vi.advanceTimersByTime(REMOTE_PROGRESS_INTERVAL_MS)
    fire('timeupdate', { currentTime: 31 })
    fire('timeupdate', { currentTime: 32 })
    expect(sent()).toEqual([['start', 0, false], ['progress', 31, false]])
  })

  it('fechar depois de o player largar o vídeo leva a última posição', () => {
    const { fire, unmount } = player()
    fire('playing')
    fire('timeupdate', { currentTime: 77 })
    fire('timeupdate', { currentTime: 0, duration: NaN })
    unmount()
    expect(sent().at(-1)).toEqual(['stop', 77, true])
  })

  it('o fim do arquivo é uma parada só, sem a pausa que o navegador dispara antes', () => {
    const { fire, unmount } = player()
    fire('playing')
    fire('pause', { currentTime: 600, paused: true, ended: true })
    fire('ended')
    unmount()
    expect(sent()).toEqual([['start', 0, false], ['stop', 600, true]])
  })

  it('usa o endereço aberto agora e recomeça ao trocar de título', () => {
    const { fire, urlRef, rerender } = player()
    fire('playing')
    urlRef.current = STREAM.replace('chave', 'outra')
    rerender({ key: 'b' })
    fire('playing')
    expect(vi.mocked(reportRemoteProgress).mock.calls.map(([report]) => [report.event, report.stream])).toEqual([
      ['start', STREAM], ['stop', STREAM], ['start', urlRef.current],
    ])
  })

  it('fechar a página também avisa', () => {
    const uninstall = installPlaybackReportFlush()
    const { fire } = player()
    fire('playing', { currentTime: 12 })
    act(() => { window.dispatchEvent(new Event('pagehide')) })
    uninstall()
    expect(sent().at(-1)).toEqual(['stop', 12, true])
  })

  it('o que não é de servidor remoto não gera pedido', () => {
    const { fire, unmount } = player('https://cdn.exemplo.invalid/a.mp4')
    fire('playing')
    fire('pause', { paused: true })
    unmount()
    renderHook(() => useRemoteProgress({ current: null }, { current: '' }, 'x'))
    expect(reportRemoteProgress).not.toHaveBeenCalled()
  })
})
