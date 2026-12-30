import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { vi, describe, it, onTestFinished, expect, beforeEach, afterEach } from 'vitest'
import { AppContext } from '@/context/AppContext'
import type { AppContextValue } from '@/context/AppContext'
import { releaseServerMpv } from '@/lib/mpvEngineSession'
import { apiPlay, fetchAddonStreams, fetchGuide, releaseAcestream, resolveDebrid, resolveStream } from '@/api/client'
import type { AddonStream } from '@/api/client'
import { LiveSession, MAX_LINK_RENEWALS } from '@/lib/liveRecovery'
import { resetGuideCache } from '@/lib/guide'
import { makeAppContext } from '../../test/appContext'
import { fetchChannels } from '@/api/client'
import { clearProbeCache, PROBE_RENDERER_TIMEOUT_MS } from '@/lib/streamProbe'
import { installPlaybackReportFlush, reportPlayback } from '@/lib/playbackReport'
import type { Channel, ChannelGroup, ChannelVariant, StreamProbeResult } from '@/types'
import { channelToGroup } from '@/lib/groups'
import VideoPlayer, {
  clearKeyProtection,
  detectKind,
  detectKindFromContentType,
  formatPlaybackTime,
  kindLabel,
  probeFailureMessage,
} from '@/components/VideoPlayer'

// Estado compartilhado com as fábricas de mock (vi.mock é içado; vi.hoisted garante ordem).
const h = vi.hoisted(() => ({
  dropsTrack: vi.fn((_segment: Uint8Array) => false),
  hlsSupported: true,
  hlsInstances: [] as Array<{
    config: unknown
    handlers: Map<string, Array<(...args: unknown[]) => void>>
    emit: (ev: string, ...args: unknown[]) => void
    loadSource: ReturnType<typeof import('vitest')['vi']['fn']>
    attachMedia: ReturnType<typeof import('vitest')['vi']['fn']>
    destroy: ReturnType<typeof import('vitest')['vi']['fn']>
    levels: Array<{ height: number; bitrate: number }>
    currentLevel: number
  }>,
  mpegtsSupported: true,
  logListeners: [] as Array<(...args: unknown[]) => void>,
  mpegtsPlayers: [] as Array<{
    url: string
    config: { liveBufferLatencyChasing: boolean; liveBufferLatencyMaxLatency: number; liveBufferLatencyMinRemain: number }
    handlers: Map<string, Array<(...args: unknown[]) => void>>
    emit: (ev: string, ...args: unknown[]) => void
    attachMediaElement: ReturnType<typeof import('vitest')['vi']['fn']>
    load: ReturnType<typeof import('vitest')['vi']['fn']>
    destroy: ReturnType<typeof import('vitest')['vi']['fn']>
    teardownCalls: string[]
  }>,
  dashPlayers: [] as Array<{
    handlers: Map<string, Array<(...args: unknown[]) => void>>
    emit: (ev: string, ...args: unknown[]) => void
    initialize: ReturnType<typeof import('vitest')['vi']['fn']>
    updateSettings: ReturnType<typeof import('vitest')['vi']['fn']>
    addRequestInterceptor: ReturnType<typeof import('vitest')['vi']['fn']>
    setProtectionData: ReturnType<typeof import('vitest')['vi']['fn']>
    destroy: ReturnType<typeof import('vitest')['vi']['fn']>
  }>,
  // Simula dash.js estourando dentro de initialize() — acontece de verdade com
  // MPD protegido, quando a detecção de CDM falha antes de o player existir.
  dashInitializeThrows: false,
}))

function makeEmitter() {
  const handlers = new Map<string, Array<(...args: unknown[]) => void>>()
  return {
    handlers,
    on(ev: string, cb: (...args: unknown[]) => void) {
      const list = handlers.get(ev) ?? []
      list.push(cb)
      handlers.set(ev, list)
    },
    emit(ev: string, ...args: unknown[]) {
      act(() => {
        for (const cb of handlers.get(ev) ?? []) cb(...args)
      })
    },
  }
}

vi.mock('@/api/client', () => ({
  fetchTracking: () => Promise.resolve({ ok: true, services: [] }),
  // Os testes instalam window.electron fake, então o player segue o caminho Electron.
  isElectron: () => Boolean((window as unknown as { electron?: unknown }).electron),
  isServerStream: (url: string) => /\/api\/addons\/(torrent|remote|acestream)\//.test(url),
  proxyUrl: (url: string, context?: string) =>
    /\/api\/addons\/(torrent|remote|acestream)\//.test(url) ? url : (window as unknown as { electron?: unknown }).electron
      ? `iptv://stream?url=${encodeURIComponent(url)}${context ? `&context=${context}` : ''}`
      : `/hls-proxy?url=${encodeURIComponent(url)}`,
  hlsTsProxyUrl: (url: string, context?: string) =>
    (window as unknown as { electron?: unknown }).electron
      ? `iptv://stream?mode=hls-ts&url=${encodeURIComponent(url)}${context ? `&context=${context}` : ''}`
      : `/stream-transcode?url=${encodeURIComponent(url)}`,
  hlsTranscodeProxyUrl: (url: string, vod = false, context?: string) =>
    (window as unknown as { electron?: unknown }).electron
      ? `iptv://stream?mode=hls-transcode&url=${encodeURIComponent(url)}${context ? `&context=${context}` : ''}`
      : `/stream-transcode?url=${encodeURIComponent(url)}${vod ? '&vod=1' : ''}`,
  fetchAddonStreams: vi.fn(),
  reportRemoteProgress: vi.fn().mockResolvedValue(true),
  resolveDebrid: vi.fn(),
  resolveStream: vi.fn(),
  releaseAcestream: vi.fn(),
  fetchChannels: vi.fn(),
  fetchGuide: vi.fn().mockResolvedValue({ ok: true, ready: true, guide: {} }),
  apiProbe: vi.fn().mockResolvedValue({ ok: true, status: 200 }),
  apiPlay: vi.fn().mockResolvedValue(undefined),
}))

vi.mock('@/lib/playbackReport', async importOriginal => ({
  ...(await importOriginal<typeof import('@/lib/playbackReport')>()),
  reportPlayback: vi.fn(),
}))

vi.mock('@/lib/hlsCodecs', async importOriginal => ({
  ...(await importOriginal<typeof import('@/lib/hlsCodecs')>()),
  hlsJsDropsTrack: h.dropsTrack,
}))

vi.mock('@/components/ChannelLogo', () => ({
  default: ({ channel }: { channel: Channel }) => <span data-testid="logo">{channel.title}</span>,
}))

vi.mock('@/components/QualityBadge', () => ({
  default: ({ quality }: { quality?: string }) => <span data-testid="quality">{quality}</span>,
}))

vi.mock('hls.js', () => {
  class MockHls {
    static isSupported = () => h.hlsSupported
    static Events = {
      MANIFEST_PARSED: 'hlsManifestParsed',
      LEVEL_SWITCHED: 'hlsLevelSwitched',
      ERROR: 'hlsError',
      BUFFER_CODECS: 'hlsBufferCodecs',
      FRAG_LOADED: 'hlsFragLoaded',
      LEVEL_LOADED: 'hlsLevelLoaded',
      AUDIO_TRACKS_UPDATED: 'hlsAudioTracksUpdated',
      AUDIO_TRACK_SWITCHING: 'hlsAudioTrackSwitching',
    }
    static ErrorTypes = { NETWORK_ERROR: 'networkError' }

    handlers: Map<string, Array<(...args: unknown[]) => void>>
    emit: (ev: string, ...args: unknown[]) => void
    on: (ev: string, cb: (...args: unknown[]) => void) => void
    off = (ev: string, cb: (...args: unknown[]) => void) => {
      this.handlers.set(ev, (this.handlers.get(ev) ?? []).filter(handler => handler !== cb))
    }
    loadSource = vi.fn()
    attachMedia = vi.fn()
    destroy = vi.fn()
    levels: Array<{ height: number; bitrate: number }> = []
    currentLevel = -1
    audioTrack = 0

    config: unknown
    constructor(config: unknown) {
      this.config = config
      const em = makeEmitter()
      this.handlers = em.handlers
      this.on = em.on
      this.emit = em.emit
      h.hlsInstances.push(this)
    }
  }
  return { default: MockHls }
})

vi.mock('mpegts.js', () => ({
  default: {
    isSupported: () => h.mpegtsSupported,
    Events: { ERROR: 'mpegtsError' },
    LoggingControl: {
      addLogListener: (l: (...args: unknown[]) => void) => { h.logListeners.push(l) },
      removeLogListener: (l: (...args: unknown[]) => void) => {
        h.logListeners = h.logListeners.filter(x => x !== l)
      },
    },
    createPlayer: (cfg: { url: string }, opts: { liveBufferLatencyChasing: boolean; liveBufferLatencyMaxLatency: number; liveBufferLatencyMinRemain: number }) => {
      const em = makeEmitter()
      const teardownCalls: string[] = []
      const track = (name: string) => vi.fn(() => { teardownCalls.push(name) })
      const player = {
        url: cfg.url,
        config: opts,
        handlers: em.handlers,
        emit: em.emit,
        on: em.on,
        attachMediaElement: vi.fn(),
        load: vi.fn(),
        teardownCalls,
        pause: track('pause'),
        unload: track('unload'),
        detachMediaElement: track('detachMediaElement'),
        destroy: track('destroy'),
      }
      h.mpegtsPlayers.push(player)
      return player
    },
  },
}))

vi.mock('dashjs', () => {
  const events = {
    STREAM_INITIALIZED: 'dashStreamInitialized',
    PLAYBACK_METADATA_LOADED: 'dashPlaybackMetadataLoaded',
    ERROR: 'dashError',
    PLAYBACK_ERROR: 'dashPlaybackError',
  }
  const MediaPlayer = Object.assign(
    () => ({
      create: () => {
        const em = makeEmitter()
        let initialized = false
        const player = {
          handlers: em.handlers,
          emit: em.emit,
          on: em.on,
          initialize: vi.fn(() => {
            if (h.dashInitializeThrows) throw new Error('capabilities indisponíveis')
            initialized = true
          }),
          updateSettings: vi.fn(),
          addRequestInterceptor: vi.fn(),
          setProtectionData: vi.fn(),
          getTracksFor: vi.fn((): { index: number; lang: string; labels: { text: string }[] }[] => []),
          getCurrentTrackFor: vi.fn((): { index: number } | null => null),
          setCurrentTrack: vi.fn(),
          // Fiel ao dash.js: destroy() passa por attachView(), que lança uma
          // string crua (não um Error) quando initialize() ainda não rodou. O
          // mock antigo era um vi.fn() silencioso e por isso a suíte passava
          // enquanto o app real morria no boot com unhandled rejection.
          destroy: vi.fn(() => {
            if (!initialized) throw 'MediaPlayer not initialized!'
            initialized = false
          }),
        }
        h.dashPlayers.push(player)
        return player
      },
    }),
    { events },
  )
  return { MediaPlayer, Debug: { LOG_LEVEL_FATAL: 1 } }
})

function channel(overrides: Partial<Channel> = {}): Channel {
  return {
    id: 'globo-hd',
    title: 'Globo HD',
    url: 'http://example.test/globo.m3u8',
    logo: '',
    group: 'Abertos',
    source: 'fonte-a',
    quality: 'HD',
    tvg_id: 'globo-hd',
    ...overrides,
  }
}

interface ElectronMock {
  streamProbe: ReturnType<typeof vi.fn>
  mpvPlay: ReturnType<typeof vi.fn>
  onMpvClosed?: (cb: (url: string) => void) => () => void
}

function installElectron(overrides: Partial<ElectronMock> = {}): ElectronMock {
  const electron: ElectronMock = {
    streamProbe: vi.fn().mockResolvedValue({ ok: true, status: 200 } satisfies StreamProbeResult),
    mpvPlay: vi.fn().mockResolvedValue({ ok: true }),
    ...overrides,
  }
  Object.defineProperty(window, 'electron', { configurable: true, value: electron })
  return electron
}

function removeElectron() {
  Object.defineProperty(window, 'electron', { configurable: true, value: undefined })
}

function renderPlayer(opts: {
  channel?: Channel
  mode?: 'inline' | 'mpv'
  variants?: ChannelVariant[]
  mpvAvailable?: boolean
  props?: Partial<React.ComponentProps<typeof VideoPlayer>>
  context?: Partial<AppContextValue>
} = {}) {
  const ch = opts.channel ?? channel()
  const onClose = vi.fn()
  const onSwitchMode = vi.fn()
  const onPlay = vi.fn()
  const ctx = makeAppContext({ mpvAvailable: opts.mpvAvailable ?? true, ...opts.context })
  const utils = render(
    <AppContext.Provider value={ctx}>
      <VideoPlayer
        channel={ch}
        mode={opts.mode ?? 'inline'}
        variants={opts.variants}
        onClose={onClose}
        onSwitchMode={onSwitchMode}
        onPlay={onPlay}
        {...opts.props}
      />
    </AppContext.Provider>,
  )
  // Troca de canal sem desmontar: é assim que o app reusa o mesmo <video>.
  const switchChannel = (next: Channel) => utils.rerender(
    <AppContext.Provider value={ctx}>
      <VideoPlayer
        channel={next}
        mode={opts.mode ?? 'inline'}
        variants={opts.variants}
        onClose={onClose}
        onSwitchMode={onSwitchMode}
        onPlay={onPlay}
        {...opts.props}
      />
    </AppContext.Provider>,
  )
  return { ...utils, channel: ch, onClose, onSwitchMode, onPlay, switchChannel }
}

function getVideo(): HTMLVideoElement {
  const video = document.querySelector('video')
  if (!video) throw new Error('elemento <video> não renderizado')
  return video
}

async function waitPlaying() {
  await waitFor(() => {
    expect(screen.getByLabelText('Alternar mudo')).toBeInTheDocument()
  })
}

async function waitErrorPanel() {
  await waitFor(() => {
    expect(screen.getByText('Fonte indisponível')).toBeInTheDocument()
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  clearProbeCache()
  resetGuideCache()
  localStorage.clear()
  h.hlsSupported = true
  h.mpegtsSupported = true
  h.hlsInstances.length = 0
  h.mpegtsPlayers.length = 0
  h.logListeners.length = 0
  h.dashPlayers.length = 0
  h.dashInitializeThrows = false
  installElectron()
  vi.mocked(fetchChannels).mockResolvedValue({
    ok: true,
    total: 0,
    offset: 0,
    limit: 10,
    channels: [],
  })
  Object.defineProperty(window.HTMLElement.prototype, 'requestFullscreen', {
    configurable: true,
    value: vi.fn().mockResolvedValue(undefined),
  })
  Object.defineProperty(document, 'exitFullscreen', {
    configurable: true,
    value: vi.fn().mockResolvedValue(undefined),
  })
  Object.defineProperty(document, 'fullscreenElement', {
    configurable: true,
    get: () => null,
  })
})

afterEach(() => {
  vi.useRealTimers()
  removeElectron()
})

describe('VideoPlayer - recuperação após iniciar', () => {
  it.each(['loadedmetadata', 'loadeddata', 'canplay'])('erro nativo após %s ainda tenta outra fonte', async event => {
    removeElectron()
    h.mpegtsSupported = false
    h.hlsSupported = false
    const current = channel({ url: 'http://example.test/live.ts' })
    const next = channel({ id: 'next', url: 'http://example.test/next.ts' })
    const variants = [current, next]
    const { onPlay } = renderPlayer({ channel: current, variants })
    await waitFor(() => expect(getVideo().getAttribute('src')).toContain('/stream-transcode'))
    fireEvent(getVideo(), new Event(event))
    fireEvent(getVideo(), new Event('error'))
    expect(onPlay).toHaveBeenCalledExactlyOnceWith(next, 'inline', variants)
  })

  async function startLive(catalog?: Channel['catalog']) {
    const current = channel({ catalog })
    const next = channel({ id: 'next', url: 'http://example.test/next.m3u8' })
    const variants = [current, next]
    const utils = renderPlayer({ channel: current, variants })
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const video = getVideo()
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    vi.useFakeTimers()
    fireEvent(video, new Event('loadeddata'))
    return { ...utils, video, next, variants }
  }

  it('live que chega ao fim tenta o relay da mesma fonte antes de trocar', async () => {
    const { video, onPlay } = await startLive()
    fireEvent(video, new Event('ended'))
    await act(() => vi.dynamicImportSettled())
    expect(onPlay).not.toHaveBeenCalled()
    // Electron: HLS que encerra passa pelo relay HLS→TS antes de outra fonte.
    expect(h.mpegtsPlayers).toHaveLength(1)
  })

  it('live que abriu e não avança por 8 segundos passa ao relay uma única vez', async () => {
    const { onPlay } = await startLive()
    act(() => vi.advanceTimersByTime(7000))
    expect(h.mpegtsPlayers).toHaveLength(0)
    act(() => vi.advanceTimersByTime(2000))
    await act(() => vi.dynamicImportSettled())
    expect(h.mpegtsPlayers).toHaveLength(1)
    act(() => vi.advanceTimersByTime(30000))
    await act(() => vi.dynamicImportSettled())
    expect(h.mpegtsPlayers).toHaveLength(1)
    expect(onPlay).not.toHaveBeenCalled()
  })

  /** Vídeo avançando de segundo em segundo. */
  const playFor = (video: HTMLVideoElement, seconds: number) => {
    for (let i = 0; i < seconds; i++) {
      video.currentTime += 1
      act(() => vi.advanceTimersByTime(1000))
    }
  }

  const setPaused = (video: HTMLVideoElement, paused: boolean) => {
    Object.defineProperty(video, 'paused', { configurable: true, value: paused })
    fireEvent(video, new Event(paused ? 'pause' : 'play'))
  }

  it('CORS no ar troca de transporte sem gastar tentativa e a próxima queda reabre o proxy', async () => {
    removeElectron()
    const url = 'https://stable.test/live.m3u8'
    const retry = vi.spyOn(LiveSession.prototype, 'retry')
    onTestFinished(() => retry.mockRestore())
    renderPlayer({ channel: channel({ url }) })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    vi.useFakeTimers()
    const video = getVideo()
    setPaused(video, false)
    fireEvent.loadedData(video)
    playFor(video, 11)
    h.hlsInstances[0].emit('hlsError', 'event', { fatal: true, type: 'networkError' })
    await act(() => vi.dynamicImportSettled())
    expect(retry).not.toHaveBeenCalled()
    expect(h.hlsInstances[1].loadSource).toHaveBeenCalledWith(`/hls-proxy?url=${encodeURIComponent(url)}`)
    fireEvent.loadedData(video)
    playFor(video, 11)
    fireEvent.ended(video)
    await act(() => vi.dynamicImportSettled())
    expect(retry).toHaveBeenCalledTimes(1)
    expect(h.hlsInstances[2].loadSource).toHaveBeenCalledWith(`/hls-proxy?url=${encodeURIComponent(url)}`)
  })

  it('canal no ar que termina reabre o mesmo HLS na hora, sem descer para o relay', async () => {
    const { video, onPlay } = await startLive()
    playFor(video, 11)
    fireEvent(video, new Event('ended'))
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
    expect(h.hlsInstances[0].destroy).toHaveBeenCalled()
    expect(h.mpegtsPlayers).toHaveLength(0)
    expect(onPlay).not.toHaveBeenCalled()
    expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
  })

  it('erro fatal e travamento no ar também reabrem o mesmo caminho', async () => {
    const { video } = await startLive()
    playFor(video, 11)
    h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true, details: 'levelLoadError' })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
    fireEvent(video, new Event('loadeddata'))
    playFor(video, 11)
    act(() => vi.advanceTimersByTime(9000))
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(3)
    expect(h.mpegtsPlayers).toHaveLength(0)
  })

  it('programa gravado publicado como canal pode terminar', async () => {
    const { video, onPlay } = await startLive()
    Object.defineProperty(video, 'duration', { configurable: true, value: 3000 })
    playFor(video, 11)
    fireEvent(video, new Event('ended'))
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(1)
    expect(h.mpegtsPlayers).toHaveLength(0)
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('janela longa de HLS ao vivo não é confundida com programa gravado', async () => {
    const { video } = await startLive()
    h.hlsInstances[0].emit('hlsLevelLoaded', 'hlsLevelLoaded', { details: { live: true } })
    Object.defineProperty(video, 'duration', { configurable: true, value: 3000 })
    playFor(video, 11)
    fireEvent(video, new Event('ended'))
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
  })

  it('janela longa que era ao vivo e fecha com fim marcado reabre', async () => {
    const { video } = await startLive()
    h.hlsInstances[0].emit('hlsLevelLoaded', 'hlsLevelLoaded', { details: { live: true, totalduration: 1800 } })
    playFor(video, 11)
    h.hlsInstances[0].emit('hlsLevelLoaded', 'hlsLevelLoaded', { details: { live: false, totalduration: 1800 } })
    fireEvent(video, new Event('ended'))
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
  })

  it('sem rede espera ela voltar em vez de gastar tentativas', async () => {
    const { video } = await startLive()
    playFor(video, 11)
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    fireEvent(video, new Event('ended'))
    act(() => vi.advanceTimersByTime(60000))
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(1)
    online.mockReturnValue(true)
    act(() => { window.dispatchEvent(new Event('online')); vi.advanceTimersByTime(0) })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
    online.mockRestore()
  })

  /** Abre um canal, deixa o relógio falso e toca 11 s. */
  async function onAir(opts: Parameters<typeof renderPlayer>[0], opened: () => void, start: () => void) {
    const utils = renderPlayer(opts)
    await waitFor(opened)
    const video = getVideo()
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    vi.useFakeTimers()
    act(start)
    playFor(video, 11)
    return { ...utils, video }
  }

  it('MPEG-TS que perde a conexão no ar reabre a mesma origem', async () => {
    const { onPlay } = await onAir(
      { channel: channel({ url: 'http://example.test/canal.ts' }) },
      () => expect(h.mpegtsPlayers).toHaveLength(1),
      () => { fireEvent(getVideo(), new Event('loadeddata')) },
    )
    h.mpegtsPlayers[0].emit('mpegtsError')
    await act(() => vi.dynamicImportSettled())
    expect(h.mpegtsPlayers).toHaveLength(2)
    expect(h.mpegtsPlayers[1].url).toBe(h.mpegtsPlayers[0].url)
    expect(h.mpegtsPlayers[0].teardownCalls).toContain('destroy')
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('DASH que cai no ar reabre direto; DRM recusado não insiste', async () => {
    await onAir(
      { channel: channel({ url: 'http://example.test/live.mpd' }) },
      () => expect(h.dashPlayers).toHaveLength(1),
      () => { fireEvent(getVideo(), new Event('loadeddata')) },
    )
    h.dashPlayers[0].emit('dashPlaybackError')
    await act(() => vi.dynamicImportSettled())
    expect(h.dashPlayers).toHaveLength(2)
    expect(h.dashPlayers[1].initialize).toHaveBeenCalledWith(expect.anything(), 'http://example.test/live.mpd', true)
    fireEvent(getVideo(), new Event('loadeddata'))
    playFor(getVideo(), 11)
    h.dashPlayers[1].emit('dashError', { error: { message: 'Key system access denied!' } })
    await act(() => vi.dynamicImportSettled())
    expect(h.dashPlayers).toHaveLength(2)
  })

  it('DASH que abre o manifesto e nunca mostra imagem falha no prazo, sem contar como no ar', async () => {
    const next = channel({ id: 'next', url: 'http://example.test/next.m3u8' })
    const current = channel({ url: 'http://example.test/live.mpd', clear_keys: { '00000000000000000000000000000001': '00000000000000000000000000000002' } })
    const { onPlay } = renderPlayer({ channel: current, variants: [current, next] })
    await waitFor(() => expect(h.dashPlayers).toHaveLength(1))
    vi.useFakeTimers()
    h.dashPlayers[0].emit('dashStreamInitialized')
    h.dashPlayers[0].emit('dashError', { error: { message: 'Key system access denied!' } })
    await act(() => vi.dynamicImportSettled())
    // Nunca esteve no ar: troca de fonte comum, sem reconexão.
    expect(h.dashPlayers).toHaveLength(1)
    expect(onPlay).toHaveBeenCalledExactlyOnceWith(next, 'inline', [current, next])
  })

  it('DASH mudo depois do manifesto passa ao caminho seguinte em 15 segundos', async () => {
    // A primeira montagem só carrega o módulo; o prazo corre no relógio falso.
    const first = renderPlayer({ channel: channel({ url: 'http://example.test/live.mpd' }) })
    await waitFor(() => expect(h.dashPlayers).toHaveLength(1))
    vi.useFakeTimers()
    first.unmount()
    renderPlayer({ channel: channel({ url: 'http://example.test/live.mpd' }) })
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    await act(() => vi.dynamicImportSettled())
    const player = h.dashPlayers.at(-1)!
    player.emit('dashStreamInitialized')
    await act(async () => { await vi.advanceTimersByTimeAsync(14_000) })
    expect(player.destroy).not.toHaveBeenCalled()
    await act(async () => { await vi.advanceTimersByTimeAsync(1_000) })
    expect(player.destroy).toHaveBeenCalled()
    expect(getVideo().src).toContain('mode=hls-transcode')
  })

  it('pausa no DASH desliga a perseguição da borda', async () => {
    const { video } = await onAir(
      { channel: channel({ url: 'http://example.test/live.mpd' }) },
      () => expect(h.dashPlayers).toHaveLength(1),
      () => { fireEvent(getVideo(), new Event('loadeddata')) },
    )
    setPaused(video, true)
    expect(h.dashPlayers[0].updateSettings).toHaveBeenLastCalledWith({ streaming: { liveCatchup: { enabled: false } } })
  })

  it('canal que cai durante a pausa só reabre no play', async () => {
    const { video } = await startLive()
    playFor(video, 11)
    setPaused(video, true)
    for (let i = 0; i < 2; i++) h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true })
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(1)
    setPaused(video, false)
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
  })

  it('pausa durante a reabertura também espera o play', async () => {
    const { video } = await startLive()
    playFor(video, 11)
    await failReopen(0)
    expect(h.hlsInstances).toHaveLength(2)
    // A pausa que o próprio player fez ao desmontar não conta.
    setPaused(video, false)
    setPaused(video, true)
    await failReopen(30_000)
    expect(h.hlsInstances).toHaveLength(2)
    setPaused(video, false)
    await act(async () => { await vi.advanceTimersByTimeAsync(500) })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(3)
  })

  it('pausa em elemento com erro libera o elemento, para o play voltar a valer', async () => {
    const { video } = await startLive()
    playFor(video, 11)
    setPaused(video, true)
    Object.defineProperty(video, 'error', { configurable: true, value: { code: 4 } })
    h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true })
    expect(h.hlsInstances[0].destroy).toHaveBeenCalled()
    setPaused(video, false)
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
  })

  /** Canal HLS cujo codec o MSE recusa: no desktop ele toca pelo FFmpeg. */
  async function onAirThroughFfmpeg(list: () => string, other?: Channel) {
    onTestFinished(() => { vi.unstubAllGlobals() })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(list())))
    const current = channel()
    const utils = renderPlayer({ channel: current, variants: other ? [current, other] : undefined })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    const video = getVideo()
    Object.defineProperty(video, 'videoWidth', { configurable: true, value: 1280 })
    vi.useFakeTimers()
    h.hlsInstances[0].emit('hlsError', 'hlsError', { details: 'bufferAddCodecError' })
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    fireEvent(video, new Event('loadeddata'))
    const opened = vi.spyOn(video, 'src', 'set')
    playFor(video, 11)
    return { ...utils, video, opened, current }
  }
  const mediaList = (segments: number, ended: boolean) =>
    ['#EXTM3U', ...Array.from({ length: segments }, (_, i) => `#EXTINF:10,\n${i}.ts`), ended ? '#EXT-X-ENDLIST' : ''].join('\n')

  it('programa gravado tocado pelo FFmpeg termina sem recomeçar', async () => {
    const { video, opened, onPlay } = await onAirThroughFfmpeg(() => mediaList(360, true))
    fireEvent(video, new Event('ended'))
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
    expect(opened).not.toHaveBeenCalled()
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('canal pelo FFmpeg só reabre quando a lista da origem volta a ser ao vivo', async () => {
    let ended = false
    const { video, opened } = await onAirThroughFfmpeg(() => mediaList(5, ended))
    ended = true
    fireEvent(video, new Event('ended'))
    await act(async () => { await vi.advanceTimersByTimeAsync(4_000) })
    expect(opened).not.toHaveBeenCalled()
    ended = false
    await act(async () => { await vi.advanceTimersByTimeAsync(3_000) })
    expect(opened).toHaveBeenCalledWith(expect.stringContaining('mode=hls-transcode'))
  })

  it('origem muda pelo FFmpeg dá lugar à outra fonte depois de uma tentativa', async () => {
    const next = channel({ id: 'next', url: 'http://example.test/next.m3u8' })
    const { opened, onPlay, current } = await onAirThroughFfmpeg(() => mediaList(5, false), next)
    await act(async () => { await vi.advanceTimersByTimeAsync(12_000) })
    expect(opened).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(11_000) })
    expect(onPlay).not.toHaveBeenCalled()
    await act(async () => { await vi.advanceTimersByTimeAsync(2_000) })
    expect(onPlay).toHaveBeenCalledExactlyOnceWith(next, 'inline', [current, next])
  })

  it('erro no meio de programa gravado não vira queda de canal', async () => {
    const { video } = await startLive()
    Object.defineProperty(video, 'duration', { configurable: true, value: 3000 })
    playFor(video, 11)
    h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true })
    await act(() => vi.dynamicImportSettled())
    // Segue para o relay da mesma fonte, como qualquer falha de arquivo.
    expect(h.hlsInstances).toHaveLength(1)
    expect(h.mpegtsPlayers).toHaveLength(1)
  })

  it('origem muda dá lugar à outra fonte em duas tentativas de 5 segundos', async () => {
    const { video, next, variants, onPlay } = await startLive()
    playFor(video, 11)
    await act(async () => { await vi.advanceTimersByTimeAsync(8_000) })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(5_500) })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(3)
    expect(onPlay).not.toHaveBeenCalled()
    await act(async () => { await vi.advanceTimersByTimeAsync(5_000) })
    expect(onPlay).toHaveBeenCalledExactlyOnceWith(next, 'inline', variants)
  })

  it('FFmpeg do desktop com duração finita não é confundido com transmissão encerrada', async () => {
    const { video, onPlay } = await startLive()
    h.hlsInstances[0].emit('hlsLevelLoaded', 'hlsLevelLoaded', { details: { live: true } })
    // Queda antes de estabilizar desce pelos caminhos da mesma fonte.
    h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true })
    await act(() => vi.dynamicImportSettled())
    h.mpegtsPlayers[0].emit('mpegtsError')
    await act(() => vi.dynamicImportSettled())
    expect(video.getAttribute('src')).toContain('mode=hls-transcode')
    Object.defineProperty(video, 'videoWidth', { configurable: true, value: 1280 })
    Object.defineProperty(video, 'duration', { configurable: true, value: 12 })
    fireEvent(video, new Event('loadeddata'))
    expect(video.getAttribute('src')).toContain('mode=hls-transcode')
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('no player da Apple, voltar no tempo é escolha e não é desfeito', async () => {
    removeElectron()
    h.mpegtsSupported = false
    h.hlsSupported = false
    const range = { end: 100 }
    const { video } = await onAir(
      { channel: channel({ url: 'http://example.test/live.ts' }) },
      () => expect(getVideo().getAttribute('src')).toContain('/stream-transcode'),
      () => {
        Object.defineProperty(getVideo(), 'seekable', { configurable: true, value: { length: 1, start: () => 0, end: () => range.end } })
        getVideo().currentTime = 90
        fireEvent(getVideo(), new Event('loadeddata'))
      },
    )
    const stallThenMove = () => {
      act(() => vi.advanceTimersByTime(4_000))
      video.currentTime += 1
      act(() => vi.advanceTimersByTime(1_000))
    }
    // Travada: volta à distância normal da borda.
    range.end = 140
    stallThenMove()
    expect(video.currentTime).toBe(130)
    act(() => { fireEvent(video, new Event('seeking')); vi.advanceTimersByTime(1_000) })
    // Quem assiste volta um minuto: a travada seguinte não o traz de volta.
    video.currentTime = 70
    fireEvent(video, new Event('seeking'))
    act(() => vi.advanceTimersByTime(1_000))
    stallThenMove()
    expect(video.currentTime).toBe(71)
  })

  describe('torrent pela conta debrid (ADD-07)', () => {
    const debrid = { info_hash: 'a'.repeat(40), file_idx: 3, filename: 'lua.mp4', name: 'TorBox' }
    const signed = 'https://cdn.example.test/lua.mp4?assinatura=x'
    const movie = (overrides: Partial<Channel> = {}) => channel({ id: 'addon:tt1#0', url: '', debrid, catalog: { country: '', language: '', kind: 'movie', genre: '', quality: 'HD', validation_status: 'ok' }, ...overrides })
    /** Pedido que só termina quando o teste manda, ou quando é abortado. */
    const pending = () => {
      let finish: (url: string) => void = () => {}
      vi.mocked(resolveDebrid).mockImplementation((_stream, signal) => new Promise((done, fail) => {
        finish = url => done({ url, name: 'TorBox' })
        signal.addEventListener('abort', () => fail(new DOMException('abortado', 'AbortError')))
      }))
      return (url: string) => finish(url)
    }
    beforeEach(() => { vi.mocked(resolveDebrid).mockReset() })

    it('espera o link, toca como HTTP e não o entrega à biblioteca', async () => {
      const finish = pending()
      const saveVodProgress = vi.fn()
      renderPlayer({ channel: movie(), context: { saveVodProgress } })
      expect(await screen.findByText('Pedindo ao debrid')).toBeInTheDocument()
      expect(screen.getByText('Pedindo o link à sua conta TorBox…', { selector: 'p' })).toBeInTheDocument()
      expect(resolveDebrid).toHaveBeenCalledWith(debrid, expect.any(AbortSignal))
      const video = getVideo()
      await act(async () => finish(signed))
      await waitFor(() => expect(decodeURIComponent(video.src)).toContain(signed))
      expect(screen.queryByRole('button', { name: 'Cancelar pedido' })).not.toBeInTheDocument()
      Object.defineProperty(video, 'duration', { configurable: true, value: 600 })
      video.currentTime = 90
      fireEvent(video, new Event('loadeddata'))
      fireEvent(video, new Event('pause'))
      await waitFor(() => expect(saveVodProgress).toHaveBeenCalled())
      expect(JSON.stringify(saveVodProgress.mock.calls)).not.toContain('assinatura')
    })

    it('cancelar aborta o pedido e não pula para a próxima fonte', async () => {
      const finish = pending()
      const other = { ...channel({ id: 'outra' }), label: 'Outra' } as ChannelVariant
      const { onPlay } = renderPlayer({ channel: movie(), variants: [{ ...movie(), label: 'Debrid' } as ChannelVariant, other] })
      fireEvent.click(await screen.findByRole('button', { name: 'Cancelar pedido' }))
      expect(vi.mocked(resolveDebrid).mock.calls[0][1].aborted).toBe(true)
      expect(screen.getAllByText('Pedido cancelado').length).toBeGreaterThan(0)
      expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
      await act(async () => finish(signed))
      expect(onPlay).not.toHaveBeenCalled()
      // Tentar de novo faz outro pedido.
      fireEvent.click(screen.getByRole('button', { name: 'Testar novamente' }))
      expect(await screen.findByText('Pedindo ao debrid')).toBeInTheDocument()
      expect(resolveDebrid).toHaveBeenCalledTimes(2)
    })

    it('fechar o player no meio também cancela', async () => {
      pending()
      const { unmount } = renderPlayer({ channel: movie() })
      await screen.findByText('Pedindo ao debrid')
      unmount()
      expect(vi.mocked(resolveDebrid).mock.calls[0][1].aborted).toBe(true)
    })

    it('sem o motor ligado, a falha mostra o motivo e nada toca por P2P', async () => {
      vi.mocked(resolveDebrid).mockRejectedValue(new Error('TorBox: a chave foi recusada'))
      renderPlayer({ channel: movie() })
      expect(await screen.findByText('TorBox: a chave foi recusada')).toBeInTheDocument()
      expect(getVideo().getAttribute('src')).toBeNull()
    })

    it('com o motor ligado, a falha passa ao torrent e avisa', async () => {
      const ticket = 'http://backend.test/api/addons/torrent/b.1.9.ab/lua.mp4'
      vi.mocked(resolveDebrid).mockRejectedValue('fora do ar')
      renderPlayer({ channel: movie({ url: ticket }) })
      await waitFor(() => expect(getVideo().src).toBe(ticket))
      expect(screen.getByText('fora do ar. Tocando pelo motor de torrent do servidor (P2P).')).toBeInTheDocument()
    })

    it('mpv recebe o link; sem ele, o motor; sem os dois, o erro', async () => {
      const electron = installElectron()
      vi.mocked(resolveDebrid).mockResolvedValueOnce({ url: signed, name: 'TorBox' })
      renderPlayer({ channel: movie(), mode: 'mpv' }).unmount()
      renderPlayer({ channel: movie(), mode: 'mpv' })
      await waitFor(() => expect(electron.mpvPlay).toHaveBeenCalledWith(signed, expect.any(String), undefined, false))
      vi.mocked(resolveDebrid).mockRejectedValue(new Error('TorBox: fora do cache'))
      renderPlayer({ channel: movie({ id: 'b', url: 'http://backend.test/api/addons/torrent/t/x' }), mode: 'mpv' })
      await waitFor(() => expect(electron.mpvPlay).toHaveBeenLastCalledWith('http://backend.test/api/addons/torrent/t/x', expect.any(String), undefined, false))
      renderPlayer({ channel: movie({ id: 'c' }), mode: 'mpv' })
      expect(await screen.findByText('Não foi possível abrir no mpv: TorBox: fora do cache')).toBeInTheDocument()
    })
  })

  describe('NZB e AceStream (ADD-21)', () => {
    const ticket = (n = 1) => `http://backend.test/api/addons/acestream/s${n}.1.ab/index.m3u8`
    const resolver = { kind: 'acestream' as const, id: 'c'.repeat(40), filename: '', name: 'AceStream' }
    const ace = (overrides: Partial<Channel> = {}) => channel({ id: 'ace', url: '', resolver, ...overrides })
    beforeEach(() => {
      h.hlsSupported = true
      h.hlsInstances.length = 0
      vi.mocked(resolveStream).mockReset().mockResolvedValue({ url: ticket(), name: 'AceStream' })
      vi.mocked(releaseAcestream).mockReset()
    })

    it('toca o HLS do servidor e encerra a sessão ao fechar', async () => {
      const { unmount } = renderPlayer({ channel: ace() })
      await waitFor(() => expect(h.hlsInstances[0]?.loadSource).toHaveBeenCalledWith(ticket()))
      expect(resolveStream).toHaveBeenCalledWith(resolver, expect.any(AbortSignal))
      expect(releaseAcestream).not.toHaveBeenCalled()
      unmount()
      expect(vi.mocked(releaseAcestream).mock.calls).toEqual([[ticket(), false]])
    })

    it('sair da página também encerra, pelo envio próprio para isso', async () => {
      const uninstall = installPlaybackReportFlush()
      renderPlayer({ channel: ace() })
      await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
      window.dispatchEvent(new Event('pagehide'))
      expect(vi.mocked(releaseAcestream).mock.calls).toEqual([[ticket(), true]])
      uninstall()
    })

    it('no mpv, a sessão dura até ele fechar, e não até o painel fechar', async () => {
      let closed: (url: string) => void = () => {}
      const electron = installElectron({ onMpvClosed: vi.fn(cb => { closed = cb; return () => {} }) })
      const { unmount } = renderPlayer({ channel: ace(), mode: 'mpv' })
      await waitFor(() => expect(electron.mpvPlay).toHaveBeenCalledWith(ticket(), expect.any(String), undefined, true))
      unmount()
      expect(releaseAcestream).not.toHaveBeenCalled()
      closed('http://outro.test/x')
      expect(releaseAcestream).not.toHaveBeenCalled()
      closed(ticket())
      expect(vi.mocked(releaseAcestream).mock.calls).toEqual([[ticket()]])
    })

    it('no mpv do servidor, abrir outra transmissão solta a anterior antes de pedir a nova', async () => {
      removeElectron()
      const first = renderPlayer({ channel: ace(), mode: 'mpv' })
      await waitFor(() => expect(apiPlay).toHaveBeenCalledWith(ticket(), expect.any(String), true))
      first.unmount()
      expect(releaseAcestream).not.toHaveBeenCalled()
      vi.mocked(resolveStream).mockReset().mockImplementation(async () => {
        // O servidor recusa a segunda enquanto a primeira ocupa a vaga.
        if (!vi.mocked(releaseAcestream).mock.calls.length) throw new Error('ocupado')
        return { url: ticket(2), name: 'AceStream' }
      })
      renderPlayer({ channel: ace({ id: 'ace2' }), mode: 'mpv' })
      await waitFor(() => expect(apiPlay).toHaveBeenCalledWith(ticket(2), expect.any(String), true))
      expect(vi.mocked(releaseAcestream).mock.calls).toEqual([[ticket()]])
      releaseServerMpv()
    })

    it('no mpv, a resolução que chega tarde é encerrada sem abrir nada', async () => {
      const electron = installElectron()
      let finish: (found: { url: string; name: string }) => void = () => {}
      vi.mocked(resolveStream).mockImplementation(() => new Promise(done => { finish = done }))
      const { unmount } = renderPlayer({ channel: ace(), mode: 'mpv' })
      await waitFor(() => expect(resolveStream).toHaveBeenCalledTimes(1))
      unmount()
      expect(vi.mocked(resolveStream).mock.calls[0][1].aborted).toBe(true)
      await act(async () => finish({ url: ticket(), name: 'AceStream' }))
      expect(vi.mocked(releaseAcestream).mock.calls).toEqual([[ticket()]])
      expect(electron.mpvPlay).not.toHaveBeenCalled()
    })

    it('mpv que não abre devolve a vaga', async () => {
      installElectron({ mpvPlay: vi.fn().mockResolvedValue({ ok: false, error: 'mpv ausente' }) })
      renderPlayer({ channel: ace(), mode: 'mpv' })
      expect(await screen.findByText('Não foi possível abrir no mpv: mpv ausente')).toBeInTheDocument()
      expect(vi.mocked(releaseAcestream).mock.calls).toEqual([[ticket()]])
    })

    it('mostra a espera, e cancelar encerra o que ficou pronto depois', async () => {
      let finish: (found: { url: string; name: string }) => void = () => {}
      vi.mocked(resolveStream).mockImplementation(() => new Promise(done => { finish = done }))
      renderPlayer({ channel: ace() })
      expect(await screen.findByText('Abrindo no AceStream')).toBeInTheDocument()
      expect(screen.getByText(/pelo seu motor AceStream \(P2P\)/, { selector: 'p' })).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'Cancelar pedido' }))
      expect(vi.mocked(resolveStream).mock.calls[0][1].aborted).toBe(true)
      await act(async () => finish({ url: ticket(), name: 'AceStream' }))
      expect(releaseAcestream).toHaveBeenCalledWith(ticket())
      expect(h.hlsInstances).toHaveLength(0)
    })

    it('falha do motor mostra o motivo; tentar de novo abre outra sessão', async () => {
      renderPlayer({ channel: ace() })
      await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
      vi.mocked(resolveStream).mockRejectedValue(new Error('ninguém está transmitindo'))
      h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true, type: 'networkError', details: 'manifestLoadError' })
      fireEvent.click(await screen.findByRole('button', { name: 'Testar novamente' }))
      expect(await screen.findByText('ninguém está transmitindo')).toBeInTheDocument()
      expect(resolveStream).toHaveBeenCalledTimes(2)
      expect(releaseAcestream).toHaveBeenCalledTimes(1)
    })

    it('AceStream nunca é a reserva de outra fonte', async () => {
      vi.mocked(resolveStream).mockRejectedValue(new Error('TorBox: fora do cache'))
      const nzb = channel({ id: 'nzb', url: '', resolver: { kind: 'nzb', id: 'n1', filename: '', name: 'TorBox' } })
      const { onPlay } = renderPlayer({ channel: nzb, variants: [nzb, ace()].map(item => ({ ...item, label: item.id }) as ChannelVariant) })
      expect(await screen.findByText('TorBox: fora do cache')).toBeInTheDocument()
      expect(onPlay).not.toHaveBeenCalled()
      expect(resolveStream).toHaveBeenCalledTimes(1)
    })
  })

  describe('link que vence (portal Stalker)', () => {
    const identity = { type: 'tv', id: 'lista:0:tv:1', addon: 'lista.0', name: 'Portal', title: 'Canal', position: 0 }
    const listed = 'http://live.test/lista.m3u8'
    const link = (n: number) => `http://live.test/link${n}.m3u8`
    const portal = (overrides: Partial<Channel> = {}) => channel({ id: 'portal', url: listed, temporary: identity, ...overrides })
    const answer = (url?: string) => ({
      ok: true, addons: [],
      streams: [
        { addon: 'outro', name: 'Portal', title: 'Canal', url: 'http://outro.test/x', playable: true },
        ...(url ? [{ addon: 'lista.0', name: 'Portal', title: 'Canal', url, playable: true }] : []),
      ] as AddonStream[],
    })
    const opened = () => h.hlsInstances.map(hls => decodeURIComponent(hls.loadSource.mock.calls[0]?.[0] ?? '').split('url=')[1])
    /** O portal entrega link1, link2… ou, com `false`, nada. */
    const delivers = (on = true) => vi.mocked(fetchAddonStreams).mockImplementation(async () => {
      const count = vi.mocked(fetchAddonStreams).mock.calls.length
      return answer(on ? link(count) : undefined)
    })
    const settle = async (ms = 0) => {
      for (let i = 0; i < 3; i++) await act(async () => { await vi.advanceTimersByTimeAsync(i ? 0 : ms) })
      await act(() => vi.dynamicImportSettled())
      await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    }
    const open = (variants?: ChannelVariant[]) => onAir(
      { channel: portal(), variants },
      () => expect(h.hlsInstances).toHaveLength(1),
      () => { fireEvent(getVideo(), new Event('loadeddata')) },
    )
    beforeEach(() => { vi.mocked(fetchAddonStreams).mockReset() })

    it('cada abertura e cada volta ao ar usa um link novo', async () => {
      delivers()
      const { video } = await open()
      expect(fetchAddonStreams).toHaveBeenCalledWith('tv', 'lista:0:tv:1', expect.any(AbortSignal), undefined)
      expect(opened()).toEqual([link(1)])
      for (const turn of [2, 3]) {
        playFor(video, 11)
        fireEvent(video, new Event('ended'))
        await settle()
        expect(opened()).toHaveLength(turn)
        expect(opened().at(-1)).toBe(link(turn))
        fireEvent(video, new Event('loadeddata'))
      }
      expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
    })

    it('queda antes de firmar desce ao relay da mesma fonte, com link novo', async () => {
      delivers()
      renderPlayer({ channel: portal() })
      await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
      const video = getVideo()
      Object.defineProperty(video, 'paused', { configurable: true, value: false })
      vi.useFakeTimers()
      fireEvent(video, new Event('loadeddata'))
      // Dois avisos da mesma queda pedem um link só.
      fireEvent(video, new Event('ended'))
      fireEvent(video, new Event('ended'))
      await settle()
      expect(fetchAddonStreams).toHaveBeenCalledTimes(2)
      expect(h.mpegtsPlayers).toHaveLength(1)
      expect(decodeURIComponent(h.mpegtsPlayers[0].url)).toContain(link(2))
    })

    describe('nenhum caminho de reserva reabre o link anterior', () => {
      const ts = (n: number) => `https://live.test/link${n}.ts`
      const at = (url: string, n: number, make: (n: number) => string) => {
        const plain = decodeURIComponent(url)
        expect(plain).toContain(make(n))
        for (let old = 0; old < n; old++) expect(plain).not.toContain(make(old))
      }
      /** Abre `listado`, põe no ar e devolve o vídeo com o relógio na mão. */
      const air = async (make: (n: number) => string, ready: () => void) => {
        vi.mocked(fetchAddonStreams).mockImplementation(async () => answer(make(vi.mocked(fetchAddonStreams).mock.calls.length)))
        const view = renderPlayer({ channel: portal({ url: make(0) }) })
        await waitFor(ready)
        const video = getVideo()
        Object.defineProperty(video, 'paused', { configurable: true, value: false })
        vi.useFakeTimers()
        fireEvent(video, new Event('loadeddata'))
        return { ...view, video }
      }

      it('MPEG-TS no desktop: a conversão recebe o link novo', async () => {
        const { video } = await air(ts, () => expect(h.mpegtsPlayers).toHaveLength(1))
        at(h.mpegtsPlayers[0].url, 1, ts)
        const opened = vi.spyOn(video, 'src', 'set')
        h.mpegtsPlayers[0].emit('mpegtsError')
        await settle()
        expect(opened).toHaveBeenCalledTimes(1)
        expect(opened.mock.calls[0][0]).toContain('mode=hls-transcode')
        at(opened.mock.calls[0][0], 2, ts)
        expect(fetchAddonStreams).toHaveBeenCalledTimes(2)
      })

      it('MPEG-TS na web: proxy, conversão e player nativo recebem o link novo', async () => {
        removeElectron()
        const { video } = await air(ts, () => expect(h.mpegtsPlayers).toHaveLength(1))
        // Direto da origem; a queda de rede no ar troca para o proxy.
        expect(h.mpegtsPlayers[0].url).toBe(ts(1))
        h.mpegtsPlayers[0].emit('mpegtsError', 'NetworkError')
        await settle()
        expect(h.mpegtsPlayers).toHaveLength(2)
        expect(h.mpegtsPlayers[1].url).toContain('/hls-proxy')
        at(h.mpegtsPlayers[1].url, 2, ts)
        fireEvent(video, new Event('loadeddata'))
        h.mpegtsPlayers[1].emit('mpegtsError')
        await settle()
        expect(h.hlsInstances).toHaveLength(1)
        const converted = h.hlsInstances[0].loadSource.mock.calls[0][0]
        expect(converted).toContain('/stream-transcode')
        at(converted, 3, ts)
        fireEvent(video, new Event('loadeddata'))
        const opened = vi.spyOn(video, 'src', 'set')
        h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true })
        await settle()
        at(opened.mock.calls[0][0], 4, ts)
        expect(fetchAddonStreams).toHaveBeenCalledTimes(4)
      })

      it('timestamps repetidos no ar também passam à conversão com link novo', async () => {
        const { video } = await air(ts, () => expect(h.mpegtsPlayers).toHaveLength(1))
        const opened = vi.spyOn(video, 'src', 'set')
        act(() => { for (let i = 0; i < 500 && !opened.mock.calls.length; i++) for (const log of [...h.logListeners]) log('warn', 'dtsCorrection: overlap.') })
        await settle()
        at(opened.mock.calls[0][0], 2, ts)
      })

      it('HLS na web: o proxy depois da origem recebe o link novo', async () => {
        removeElectron()
        const list = (n: number) => `https://hls.test/link${n}.m3u8`
        await air(list, () => expect(h.hlsInstances).toHaveLength(1))
        expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(list(1))
        h.hlsInstances[0].emit('hlsError', 'event', { fatal: true, type: 'networkError' })
        await settle()
        at(h.hlsInstances[1].loadSource.mock.calls[0][0], 2, list)
        expect(fetchAddonStreams).toHaveBeenCalledTimes(2)
      })

      it('DASH na web: a conversão recebe o link novo', async () => {
        removeElectron()
        const mpd = (n: number) => `https://dash.test/link${n}.mpd`
        await air(mpd, () => expect(h.dashPlayers[0]?.initialize).toHaveBeenCalled())
        h.dashPlayers[0].emit('dashPlaybackError')
        await settle()
        at(h.hlsInstances[0].loadSource.mock.calls[0][0], 2, mpd)
      })

      it('HLS negociado: o MPEG-TS original e a lista nova saem do link novo', async () => {
        const playlist = (n: number) => `https://live.test/link${n}.m3u8`
        const probe = vi.fn(async (url: string) => ({ ok: true, status: 200, contentType: 'application/x-mpegurl', playbackUrl: url.replace('.ts', '.m3u8') }))
        installElectron({ streamProbe: probe })
        await air(ts, () => expect(h.hlsInstances).toHaveLength(1))
        at(h.hlsInstances[0].loadSource.mock.calls[0][0], 1, playlist)
        h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true })
        await settle()
        expect(h.mpegtsPlayers).toHaveLength(1)
        at(h.mpegtsPlayers[0].url, 2, ts)
        expect(probe.mock.calls.map(call => call[0])).toEqual([ts(1), ts(2)])
      })

      it('na abertura, os caminhos de reserva dividem um link só', async () => {
        vi.mocked(fetchAddonStreams).mockImplementation(async () => answer(ts(vi.mocked(fetchAddonStreams).mock.calls.length)))
        renderPlayer({ channel: portal({ url: ts(0) }) })
        await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(1))
        const opened = vi.spyOn(getVideo(), 'src', 'set')
        h.mpegtsPlayers[0].emit('mpegtsError')
        await waitFor(() => expect(opened).toHaveBeenCalled())
        at(opened.mock.calls[0][0], 1, ts)
        expect(fetchAddonStreams).toHaveBeenCalledTimes(1)
      })
    })

    it('portal que para de entregar links tem um limite de pedidos', async () => {
      delivers()
      const { video, onPlay } = await open()
      playFor(video, 11)
      delivers(false)
      vi.mocked(fetchAddonStreams).mockClear()
      fireEvent(video, new Event('ended'))
      await settle()
      for (let i = 0; i < 40; i++) await settle(5000)
      expect(fetchAddonStreams).toHaveBeenCalledTimes(MAX_LINK_RENEWALS)
      expect(screen.getByText('Fonte indisponível')).toBeInTheDocument()
      expect(onPlay).not.toHaveBeenCalled()
      // O link vencido não foi aberto de novo.
      expect(opened()).toEqual([link(1)])
      // Um toque recomeça a conta.
      delivers()
      fireEvent.click(screen.getAllByRole('button', { name: 'Testar novamente' })[0])
      await settle()
      expect(h.hlsInstances).toHaveLength(2)
    })

    it('se o portal não entrega link, a fonte de endereço fixo assume', async () => {
      delivers()
      const fixed = channel({ id: 'fixa', url: 'http://example.test/fixa.m3u8' }) as ChannelVariant
      const variants = [portal() as ChannelVariant, fixed]
      const { video, onPlay } = await open(variants)
      delivers(false)
      fireEvent(video, new Event('ended'))
      await settle()
      expect(onPlay).toHaveBeenCalledExactlyOnceWith(fixed, 'inline', variants)
    })

    it('sem link novo, o da ficha vale uma única tentativa', async () => {
      vi.mocked(fetchAddonStreams).mockRejectedValue(new Error('fora do ar'))
      const { video } = await open()
      expect(opened()).toEqual([listed])
      playFor(video, 11)
      fireEvent(video, new Event('ended'))
      for (let i = 0; i < 30; i++) await settle(5000)
      expect(opened()).toEqual([listed])
      expect(screen.getByText('Fonte indisponível')).toBeInTheDocument()
    })

    it('trocar de canal durante o pedido não abre o link antigo', async () => {
      let finish: (value: ReturnType<typeof answer>) => void = () => {}
      vi.mocked(fetchAddonStreams).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
      const { switchChannel } = renderPlayer({ channel: portal() })
      await waitFor(() => expect(fetchAddonStreams).toHaveBeenCalled())
      switchChannel(channel())
      expect(vi.mocked(fetchAddonStreams).mock.calls[0][2]?.aborted).toBe(true)
      finish(answer(link(1)))
      await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
      expect(opened()).toEqual([channel().url])
    })

    it.each([true, false])('mpv abre com o link novo (entregue: %s)', async on => {
      delivers(on)
      const electron = installElectron()
      const expected = on ? link(1) : listed
      renderPlayer({ channel: portal(), mode: 'mpv' })
      await waitFor(() => expect(electron.mpvPlay).toHaveBeenCalledWith(expected, 'Globo HD', undefined, true))
      expect(apiPlay).not.toHaveBeenCalled()
    })

    it('stream de endereço fixo nunca passa por aqui', async () => {
      const { video } = await startLive()
      playFor(video, 11)
      fireEvent(video, new Event('ended'))
      await settle()
      expect(opened()).toEqual(['http://example.test/globo.m3u8', 'http://example.test/globo.m3u8'])
      expect(fetchAddonStreams).not.toHaveBeenCalled()
    })
  })

  it('player nativo (iPhone, iPad) que cai no ar recarrega o mesmo endereço', async () => {
    removeElectron()
    h.mpegtsSupported = false
    h.hlsSupported = false
    const { video, onPlay } = await onAir(
      { channel: channel({ url: 'http://example.test/live.ts' }) },
      () => expect(getVideo().getAttribute('src')).toContain('/stream-transcode'),
      () => { fireEvent(getVideo(), new Event('loadeddata')) },
    )
    const src = video.getAttribute('src')
    const opened = vi.spyOn(video, 'src', 'set')
    fireEvent(video, new Event('error'))
    await act(() => vi.dynamicImportSettled())
    expect(opened).toHaveBeenLastCalledWith(src)
    expect(onPlay).not.toHaveBeenCalled()
    expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
  })

  /** Falha a última abertura do hls.js e espera a próxima, se houver. */
  const failReopen = async (waitMs: number) => {
    h.hlsInstances.at(-1)!.emit('hlsError', 'hlsError', { fatal: true })
    await act(async () => { await vi.advanceTimersByTimeAsync(waitMs) })
    await act(() => vi.dynamicImportSettled())
  }

  it('fonte que não volta em três tentativas dá lugar à próxima, sem tela de erro', async () => {
    const { video, next, variants, onPlay } = await startLive()
    playFor(video, 11)
    await failReopen(0)
    expect(h.hlsInstances).toHaveLength(2)
    for (const wait of [500, 1500]) await failReopen(wait)
    expect(h.hlsInstances).toHaveLength(4)
    expect(onPlay).not.toHaveBeenCalled()
    await failReopen(0)
    expect(onPlay).toHaveBeenCalledExactlyOnceWith(next, 'inline', variants)
    // O caminho que tocava é o certo: relay e FFmpeg não entram na conta.
    expect(h.mpegtsPlayers).toHaveLength(0)
    expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
  })

  it('canal de fonte única continua insistindo e depois recomeça do zero', async () => {
    const { onPlay } = await onAir(
      {},
      () => expect(h.hlsInstances).toHaveLength(1),
      () => { fireEvent(getVideo(), new Event('loadeddata')) },
    )
    await failReopen(0)
    let elapsed = 0
    while (elapsed < 119_000) {
      const before = h.hlsInstances.length
      await failReopen(3000)
      expect(h.hlsInstances.length).toBe(before + 1)
      elapsed += 3000
    }
    await failReopen(3000)
    await failReopen(0)
    expect(screen.getAllByText('A transmissão caiu; reconectando ao vivo…').length).toBeGreaterThan(0)
    const before = h.hlsInstances.length
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances.length).toBe(before + 1)
    expect(onPlay).not.toHaveBeenCalled()
    expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
  })

  it('origem recusando e imagem parada reabre em 2 segundos, sem esperar os 8', async () => {
    const { video } = await startLive()
    playFor(video, 11)
    h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: false, type: 'networkError' })
    playFor(video, 2)
    expect(h.hlsInstances).toHaveLength(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
  })

  it('lista que volta ainda encerrada não repete os últimos segundos', async () => {
    const { video } = await startLive()
    h.hlsInstances[0].emit('hlsLevelLoaded', 'hlsLevelLoaded', { details: { live: true } })
    playFor(video, 11)
    // Fim marcado com o canal ainda no ar: toca o que já está no buffer.
    h.hlsInstances[0].emit('hlsLevelLoaded', 'hlsLevelLoaded', { details: { live: false } })
    expect(h.hlsInstances[0].destroy).not.toHaveBeenCalled()
    fireEvent(video, new Event('ended'))
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
    h.hlsInstances[1].emit('hlsLevelLoaded', 'hlsLevelLoaded', { details: { live: false } })
    expect(h.hlsInstances[1].destroy).toHaveBeenCalled()
    await act(async () => { await vi.advanceTimersByTimeAsync(500) })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(3)
  })

  it('avanço real, pausa e seek não são tratados como travamento', async () => {
    const { video, onPlay, unmount } = await startLive()
    for (let i = 1; i <= 30; i++) {
      video.currentTime = i
      act(() => vi.advanceTimersByTime(1000))
    }
    Object.defineProperty(video, 'paused', { configurable: true, value: true })
    act(() => vi.advanceTimersByTime(30000))
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    Object.defineProperty(video, 'seeking', { configurable: true, value: true })
    act(() => vi.advanceTimersByTime(30000))
    expect(onPlay).not.toHaveBeenCalled()
    unmount()
    act(() => vi.advanceTimersByTime(30000))
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('buraco curto no buffer após reconexão é saltado em vez de travar', async () => {
    const { video, onPlay } = await startLive()
    video.currentTime = 10
    Object.defineProperty(video, 'buffered', {
      configurable: true,
      value: { length: 2, start: (i: number) => [0, 11.5][i], end: (i: number) => [10, 40][i] },
    })
    act(() => vi.advanceTimersByTime(2000))
    expect(video.currentTime).toBeCloseTo(11.55)
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('VOD pode terminar ou permanecer parado sem trocar de fonte', async () => {
    const { video, onPlay } = await startLive({ kind: 'movie' })
    fireEvent(video, new Event('ended'))
    act(() => vi.advanceTimersByTime(30000))
    expect(onPlay).not.toHaveBeenCalled()
  })
})

describe('formatPlaybackTime', () => {
  it('formata durações curtas e longas', () => {
    expect(formatPlaybackTime(5)).toBe('0:05')
    expect(formatPlaybackTime(65)).toBe('1:05')
    expect(formatPlaybackTime(3661)).toBe('1:01:01')
    expect(formatPlaybackTime(Number.POSITIVE_INFINITY)).toBe('0:00')
  })
})

describe('detectKind / detectKindFromContentType', () => {
  it('detecta HLS por extensão .m3u8 e .m3u', () => {
    expect(detectKind('http://ex.com/stream.m3u8')).toBe('hls')
    // Servidor de filmes que dá o nome .txt ao manifesto.
    expect(detectKind('http://ex.com/hls/master.txt')).toBe('hls')
    expect(detectKind('http://ex.com/stream.m3u')).toBe('hls')
  })

  it('detecta HLS por query param e por substring m3u8', () => {
    expect(detectKind('http://ex.com/live?type=hls')).toBe('hls')
    expect(detectKind('http://ex.com/get?format=m3u8')).toBe('hls')
    expect(detectKind('http://ex.com/proxy/m3u8/canal')).toBe('hls')
  })

  it('detecta MPEG-TS por extensão .ts/.m2ts e query param', () => {
    expect(detectKind('http://ex.com/stream.ts')).toBe('mpegts')
    expect(detectKind('http://ex.com/stream.m2ts')).toBe('mpegts')
    expect(detectKind('http://ex.com/live?output=ts')).toBe('mpegts')
  })

  it('detecta progressive por extensões de vídeo', () => {
    for (const ext of ['mp4', 'webm', 'mkv', 'avi']) {
      expect(detectKind(`http://ex.com/video.${ext}`)).toBe('progressive')
    }
  })

  it('detecta DASH por extensão .mpd', () => {
    expect(detectKind('http://ex.com/stream.mpd')).toBe('dash')
  })

  it('detecta external para rtmp:// e rtsp://', () => {
    expect(detectKind('rtmp://server/app/stream')).toBe('external')
    expect(detectKind('rtsp://server/stream')).toBe('external')
  })

  it('retorna unknown para URL sem extensão e trata URL inválida sem lançar', () => {
    expect(detectKind('http://ex.com/canal/123')).toBe('unknown')
    expect(detectKind('not a url at all')).toBe('unknown')
  })

  it('Content-Type de playlist HLS sobrepõe extensão', () => {
    expect(detectKindFromContentType('application/vnd.apple.mpegurl')).toBe('hls')
    expect(detectKindFromContentType('application/x-mpegurl; charset=utf-8')).toBe('hls')
    expect(detectKindFromContentType('audio/x-mpegurl')).toBe('hls')
  })

  it('Content-Type de transport stream → mpegts', () => {
    expect(detectKindFromContentType('video/mp2t')).toBe('mpegts')
    expect(detectKindFromContentType('video/mpeg')).toBe('mpegts')
    expect(detectKindFromContentType('audio/mp2t')).toBe('mpegts')
  })

  it('Content-Type de vídeo progressivo → progressive', () => {
    expect(detectKindFromContentType('video/mp4')).toBe('progressive')
    expect(detectKindFromContentType('application/mp4')).toBe('progressive')
    expect(detectKindFromContentType('video/webm')).toBe('progressive')
    expect(detectKindFromContentType('video/ogg')).toBe('progressive')
  })

  it('Content-Type DASH → dash; desconhecido/vazio → null', () => {
    expect(detectKindFromContentType('application/dash+xml')).toBe('dash')
    expect(detectKindFromContentType('application/octet-stream')).toBeNull()
    expect(detectKindFromContentType('')).toBeNull()
  })

  it('kindLabel cobre todos os tipos', () => {
    expect(kindLabel('hls')).toBe('HLS')
    expect(kindLabel('mpegts')).toBe('MPEG-TS live')
    expect(kindLabel('progressive')).toBe('Vídeo progressivo')
    expect(kindLabel('external')).toBe('Player externo')
    expect(kindLabel('dash')).toBe('DASH (MPD)')
    expect(kindLabel('unknown')).toBe('Stream detectado')
  })
})

describe('probeFailureMessage - mensagens por status HTTP e erro de rede', () => {
  it('401 → autenticação necessária', () => {
    const msg = probeFailureMessage({ status: 401, ok: false }, 'hls')
    expect(msg).toContain('401')
    expect(msg).toContain('autenticação')
  })

  it('403 → acesso negado / IP bloqueado', () => {
    const msg = probeFailureMessage({ status: 403, ok: false }, 'hls')
    expect(msg).toContain('403')
    expect(msg).toContain('bloque')
  })

  it('404 → link não encontrado', () => {
    const msg = probeFailureMessage({ status: 404, ok: false }, 'hls')
    expect(msg).toContain('404')
    expect(msg).toContain('não encontrado')
  })

  it('406 → token de sessão expirado', () => {
    const msg = probeFailureMessage({ status: 406, ok: false }, 'hls')
    expect(msg).toContain('406')
    expect(msg).toContain('sessão')
  })

  it('410 → link permanentemente removido', () => {
    const msg = probeFailureMessage({ status: 410, ok: false }, 'hls')
    expect(msg).toContain('410')
    expect(msg).toContain('removido')
  })

  it('500 → inclui dica de JSON de erro; 503 sem a dica', () => {
    const msg500 = probeFailureMessage({ status: 500, ok: false }, 'hls')
    expect(msg500).toContain('500')
    expect(msg500).toContain('JSON')
    const msg503 = probeFailureMessage({ status: 503, ok: false }, 'hls')
    expect(msg503).toContain('503')
    expect(msg503).not.toContain('JSON')
  })

  it('status não mapeado (ex.: 418) → mensagem genérica sem loop de retry', () => {
    const msg = probeFailureMessage({ status: 418, ok: false }, 'hls')
    expect(msg).toContain('418')
    expect(msg).toContain('não vai insistir')
  })

  it('códigos de erro de rede → mensagens específicas', () => {
    expect(probeFailureMessage({ ok: false, error: 'x', errorCode: 'timeout' } as StreamProbeResult, 'hls')).toContain('Timeout')
    expect(probeFailureMessage({ ok: false, error: 'x', errorCode: 'refused' } as StreamProbeResult, 'hls')).toContain('recusada')
    expect(probeFailureMessage({ ok: false, error: 'x', errorCode: 'dns' } as StreamProbeResult, 'hls')).toContain('DNS')
    expect(probeFailureMessage({ ok: false, error: 'x', errorCode: 'reset' } as StreamProbeResult, 'hls')).toContain('resetada')
    expect(probeFailureMessage({ ok: false, error: 'x', errorCode: 'tls' } as StreamProbeResult, 'hls')).toContain('TLS')
    expect(probeFailureMessage({ ok: false, error: 'x', errorCode: 'not_in_catalog' } as StreamProbeResult, 'progressive')).toContain('catálogo publicado')
  })

  it('erro de rede genérico cita o erro; para mpegts acrescenta contexto de live', () => {
    const msg = probeFailureMessage({ ok: false, error: 'socket hang up' }, 'mpegts')
    expect(msg).toContain('socket hang up')
    expect(msg).toContain('live')
    const msgHls = probeFailureMessage({ ok: false, error: 'socket hang up' }, 'hls')
    expect(msgHls).not.toContain('live')
  })

  it('sem status nem error → mensagem de fallback', () => {
    expect(probeFailureMessage({ ok: false }, 'hls')).toContain('não respondeu')
  })
})

describe('VideoPlayer - probe e estados de erro', () => {
  it('probe com falha HTTP mostra painel de erro com a mensagem mapeada', async () => {
    installElectron({
      streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 404 }),
    })
    renderPlayer()
    await waitErrorPanel()
    expect(screen.getByText(/HTTP 404/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Testar novamente' })).toBeInTheDocument()
  })

  it('exceção no probe vira erro de rede legível', async () => {
    installElectron({
      streamProbe: vi.fn().mockRejectedValue(new Error('boom de rede')),
    })
    renderPlayer()
    await waitErrorPanel()
    expect(screen.getByText(/boom de rede/)).toBeInTheDocument()
  })

  it('mostra o nome do card, não o título da fonte', async () => {
    renderPlayer({ channel: channel({ url: '   ', title: 'BAND SPORTS [FHD]', card_name: 'BandSports' }) })
    await waitErrorPanel()
    // O cabeçalho usa o nome do card; o título da fonte segue no painel.
    expect(screen.getByRole('dialog', { name: /BandSports/ })).toBeInTheDocument()
  })

  it('canal sem URL mostra erro imediato', async () => {
    renderPlayer({ channel: channel({ url: '   ' }) })
    await waitErrorPanel()
    expect(screen.getByText('Canal sem URL de reprodução.')).toBeInTheDocument()
  })

  it('rtmp:// com mpv disponível troca para modo mpv', async () => {
    const { onSwitchMode } = renderPlayer({ channel: channel({ url: 'rtmp://srv/app' }) })
    await waitFor(() => expect(onSwitchMode).toHaveBeenCalledWith('mpv'))
  })

  it('rtmp:// sem mpv mostra erro pedindo player externo', async () => {
    renderPlayer({ channel: channel({ url: 'rtsp://srv/app' }), mpvAvailable: false })
    await waitErrorPanel()
    expect(screen.getByText(/RTMP\/RTSP precisam de player externo/)).toBeInTheDocument()
  })

  it('sem window.electron usa o probe HTTP do backend e vai ao transcode', async () => {
    // Modo web (Safari/iPad): HLS nativo é instável; o player vai direto ao
    // transcode-HLS do backend. O probe HTTP substitui o IPC do Electron.
    removeElectron()
    h.hlsSupported = false
    const { apiProbe } = await import('@/api/client')
    let resolveProbe!: (result: StreamProbeResult) => void
    vi.mocked(apiProbe).mockImplementationOnce(() => new Promise(resolve => {
      resolveProbe = resolve
    }))
    renderPlayer()
    await waitFor(() => expect(vi.mocked(apiProbe)).toHaveBeenCalledWith('http://example.test/globo.m3u8'))
    await act(async () => {
      resolveProbe({ ok: true, status: 200 })
    })
    await waitFor(() => expect(getVideo().getAttribute('src')).toContain('/stream-transcode'))
    // hls.js NÃO é usado no modo Safari (transcode é HLS nativo via video.src)
    expect(h.hlsInstances.length).toBe(0)
  })

  it('sem window.electron VOD progressivo vai ao transcode em modo vod', async () => {
    // Safari abre vários Range paralelos no MP4; o backend lê em uma conexão.
    removeElectron()
    const { apiProbe } = await import('@/api/client')
    vi.mocked(apiProbe).mockResolvedValueOnce({ ok: true, status: 200, contentType: 'video/mp4' })
    renderPlayer({ channel: channel({ url: 'http://example.test/movie/1.mp4' }) })
    await waitFor(() => expect(h.hlsInstances[0]?.loadSource).toHaveBeenCalledWith(
      expect.stringMatching(/stream-transcode.*&vod=1/),
    ))
  })

  it('stream do próprio servidor (torrent) toca direto no navegador, sem sonda nem transcode', async () => {
    removeElectron()
    const { apiProbe } = await import('@/api/client')
    vi.mocked(apiProbe).mockClear()
    const url = 'http://backend.test/api/addons/torrent/bilhete.1.9.ab/filme.mp4'
    renderPlayer({ channel: channel({ url }) })
    await waitFor(() => expect(getVideo().getAttribute('src')).toBe(url))
  })

  it('servidor remoto: pede o endereço de agora e devolve por ele o progresso', async () => {
    removeElectron()
    const { fetchAddonStreams, reportRemoteProgress } = await import('@/api/client')
    const saved = 'http://backend.test/api/addons/remote/velho.1.a.b/video.mp4'
    const fresh = 'http://backend.test/api/addons/remote/novo.2.a.b/video.mp4'
    vi.mocked(fetchAddonStreams).mockResolvedValueOnce({
      ok: true, addons: [],
      streams: [{ addon: 'servidor.1', name: 'Original', title: 'a', playable: true, url: fresh } as never],
    })
    const temporary = { type: 'movie', id: 'servidor:1:movie:x', addon: 'servidor.1', name: 'Original', title: 'a', position: 0 }
    const base = channel()
    const { unmount } = renderPlayer({ channel: { ...base, url: saved, temporary, catalog: { ...base.catalog, kind: 'movie' } } })
    await waitFor(() => expect(getVideo().getAttribute('src')).toBe(fresh))
    const video = getVideo()
    Object.defineProperty(video, 'duration', { configurable: true, value: 600 })
    Object.defineProperty(video, 'currentTime', { configurable: true, writable: true, value: 30 })
    fireEvent(video, new Event('playing'))
    fireEvent(video, new Event('pause'))
    unmount()
    expect(vi.mocked(reportRemoteProgress).mock.calls.map(([report]) => [report.stream, report.event, report.position])).toEqual([
      [fresh, 'start', 30], [fresh, 'pause', 30], [fresh, 'stop', 30],
    ])
  })

  function manifestError(code: number, errorCode: string) {
    return {
      fatal: true, type: 'networkError', details: 'manifestLoadError',
      response: { code }, networkDetails: { responseText: JSON.stringify({ errorCode }) },
    }
  }

  it('segment_timeout repete o manifesto uma vez sem gastar a recuperação ao vivo', async () => {
    removeElectron()
    const retry = vi.spyOn(LiveSession.prototype, 'retry')
    onTestFinished(() => { retry.mockRestore() })
    const { onPlay } = renderPlayer({ channel: channel({ url: 'http://example.test/live.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(1))
    h.mpegtsPlayers[0].emit('mpegtsError')
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    const first = h.hlsInstances[0]
    const src = first.loadSource.mock.calls[0][0]
    const timeout = manifestError(504, 'segment_timeout')
    first.emit('hlsError', null, timeout)
    await waitFor(() => expect(h.hlsInstances).toHaveLength(2))
    expect(first.config).toMatchObject({ manifestLoadPolicy: { default: { errorRetry: null, timeoutRetry: null } } })
    expect(h.hlsInstances[1].loadSource).toHaveBeenCalledWith(src)
    expect(retry).not.toHaveBeenCalled()
    expect(onPlay).not.toHaveBeenCalled()
    h.hlsInstances[1].emit('hlsError', null, timeout)
    expect(screen.getByText('Fonte indisponível')).toBeInTheDocument()
    expect(h.hlsInstances).toHaveLength(2)
    expect(getVideo().src).not.toContain('/stream-transcode')
  })

  it.each(['ffmpeg_start', 'ffmpeg_exit', 'session_closed'])('502 %s passa à próxima fonte', async errorCode => {
    removeElectron()
    const ch = channel({ url: 'http://example.test/live.ts' })
    const variants = [{ ...ch, label: 'A' }, { ...channel({ id: 'b', url: 'http://example.test/b.ts' }), label: 'B' }]
    const { onPlay } = renderPlayer({ channel: ch, variants })
    await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(1))
    h.mpegtsPlayers[0].emit('mpegtsError')
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    h.hlsInstances[0].emit('hlsError', null, manifestError(502, errorCode))
    expect(onPlay).toHaveBeenCalledWith(variants[1], 'inline', variants)
    expect(getVideo().src).not.toContain('/stream-transcode')
  })

  it('clientId acompanha as trocas de canal e muda ao remontar o player', async () => {
    removeElectron()
    const first = channel({ url: 'http://example.test/live.ts' })
    const { switchChannel, unmount } = renderPlayer({ channel: first })
    const readId = async (index: number) => {
      await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(index + 1))
      h.mpegtsPlayers[index].emit('mpegtsError')
      await waitFor(() => expect(h.hlsInstances).toHaveLength(index + 1))
      const src = h.hlsInstances[index].loadSource.mock.calls[0][0]
      return new URL(src, location.href).searchParams.get('clientId')
    }
    const id = await readId(0)
    expect(id).toMatch(/^[A-Za-z0-9_-]{16,64}$/)
    switchChannel(channel({ id: 'b', url: 'http://example.test/b.ts' }))
    expect(await readId(1)).toBe(id)
    unmount()
    renderPlayer({ channel: first })
    expect(await readId(2)).not.toBe(id)
  })

  it('Chrome web tenta MPEG-TS direto antes de gerar HLS no backend', async () => {
    removeElectron()
    renderPlayer({ channel: channel({ url: 'http://example.test/live.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(1))
    expect(h.mpegtsPlayers[0].url).toBe(new URL(`/hls-proxy?url=${encodeURIComponent('http://example.test/live.ts')}&live=1`, window.location.href).href)
    expect(getVideo().getAttribute('src') ?? '').not.toContain('/stream-transcode')
    h.mpegtsPlayers[0].emit('mpegtsError')
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(expect.stringContaining('/stream-transcode'))
    const src = h.hlsInstances[0].loadSource.mock.calls[0][0]
    h.hlsInstances[0].emit('hlsError', 'event', {
      ...manifestError(504, 'segment_timeout'), networkDetails: { responseText: '<html>Gateway Timeout</html>' },
    })
    await waitFor(() => expect(getVideo().getAttribute('src')).toBe(src))
  })

  it.each(['manifestLoadError', 'fragLoadError', 'keyLoadError'])('PWA reabre a lista inteira no proxy em %s', async details => {
    removeElectron()
    const url = `https://${details}.test/live.m3u8`
    const { onPlay, unmount } = renderPlayer({ channel: channel({ url }) })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(url)
    if (details === 'fragLoadError') fireEvent.loadedData(getVideo())
    h.hlsInstances[0].emit('hlsError', 'event', { details, type: 'networkError', fatal: false })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(2))
    expect(h.hlsInstances[0].destroy).toHaveBeenCalled()
    expect(h.hlsInstances[1].loadSource).toHaveBeenCalledWith(`/hls-proxy?url=${encodeURIComponent(url)}`)
    expect(onPlay).not.toHaveBeenCalled()
    unmount()
    const next = url.replace('live', 'outro')
    renderPlayer({ channel: channel({ url: next }) })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(3))
    expect(h.hlsInstances[2].loadSource).toHaveBeenCalledWith(`/hls-proxy?url=${encodeURIComponent(next)}`)
  })

  it('DASH aberto com proxy obrigatório não envia segmentos à origem', async () => {
    removeElectron()
    localStorage.setItem('iptv_force_proxy', '1')
    renderPlayer({ channel: channel({ url: 'https://dash.test/live.mpd' }) })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(expect.stringContaining('/stream-transcode'))
    expect(h.dashPlayers).toHaveLength(0)
  })

  it('MP4 HTTPS tenta o vídeo nativo, o proxy e por último a conversão', async () => {
    removeElectron()
    const url = 'https://movie.test/title.mp4'
    renderPlayer({ channel: channel({ url }) })
    await waitFor(() => expect(getVideo().src).toBe(url))
    fireEvent.error(getVideo())
    expect(getVideo().getAttribute('src')).toBe(`/hls-proxy?url=${encodeURIComponent(url)}`)
    fireEvent.error(getVideo())
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(expect.stringContaining('/stream-transcode'))
  })

  it('TS direto com erro de rede volta ao relay antes de converter', async () => {
    removeElectron()
    const url = 'https://ts.test/live.ts'
    renderPlayer({ channel: channel({ url }) })
    await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(1))
    expect(h.mpegtsPlayers[0].url).toBe(url)
    h.mpegtsPlayers[0].emit('mpegtsError', 'NetworkError')
    await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(2))
    expect(h.mpegtsPlayers[1].url).toContain(`/hls-proxy?url=${encodeURIComponent(url)}&live=1`)
    expect(h.hlsInstances).toHaveLength(0)
  })

  it.each(['headers', 'preferência', 'http'])('PWA usa proxy desde o início com %s', async reason => {
    removeElectron()
    if (reason === 'preferência') localStorage.setItem('iptv_force_proxy', '1')
    const url = (reason === 'http' ? 'http' : 'https') + '://privado.test/live.m3u8'
    renderPlayer({ channel: channel({ url, headers: reason === 'headers' ? { Referer: 'https://example.test' } : {} }) })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(`/hls-proxy?url=${encodeURIComponent(url)}`)
  })

  it('prefere HLS verificado na origem e dispensa TS e FFmpeg', async () => {
    removeElectron()
    const { apiProbe } = await import('@/api/client')
    const playbackUrl = 'https://provider.test/user/pass/42.m3u8'
    vi.mocked(apiProbe).mockResolvedValueOnce({ ok: true, status: 200, contentType: 'application/x-mpegurl', playbackUrl })
    renderPlayer({ channel: channel({ url: 'https://provider.test/user/pass/42.ts' }) })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(playbackUrl)
    expect(h.mpegtsPlayers).toHaveLength(0)
    expect(getVideo().dataset.streamEngine).toBe('hls')
  })

  it('HEVC sem decoder no navegador normaliza sem esperar o timeout', async () => {
    removeElectron()
    const support = vi.fn((type: string) => !type.includes('hvc1'))
    vi.stubGlobal('MediaSource', { isTypeSupported: support })
    try {
      renderPlayer({ channel: channel({ url: 'http://example.test/live.m3u8' }) })
      await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
      h.hlsInstances[0].emit('hlsBufferCodecs', 'event', { audio: { container: 'audio/mp4', codec: 'mp4a.40.2' } })
      expect(h.hlsInstances).toHaveLength(1)
      h.hlsInstances[0].emit('hlsBufferCodecs', 'event', { video: { container: 'video/mp4', codec: 'hvc1.1.6.L120.90' } })
      await waitFor(() => expect(h.hlsInstances).toHaveLength(2))
      expect(h.hlsInstances[1].loadSource).toHaveBeenCalledWith(expect.stringContaining('/stream-transcode'))
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('HLS negociado que falha volta ao MPEG-TS original da mesma fonte', async () => {
    removeElectron()
    const { apiProbe } = await import('@/api/client')
    const original = 'https://provider.test/user/pass/42.ts'
    const playbackUrl = 'https://provider.test/user/pass/42.m3u8'
    vi.mocked(apiProbe).mockResolvedValueOnce({ ok: true, status: 200, contentType: 'application/x-mpegurl', playbackUrl })
    const { onPlay } = renderPlayer({ channel: channel({ url: original }) })
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    h.hlsInstances[0].emit('hlsError', 'event', { fatal: true })
    await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(1))
    expect(h.mpegtsPlayers[0].url).toBe(original)
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('web sem suporte MPEG-TS preserva o fallback HLS nativo do Safari', async () => {
    removeElectron()
    h.mpegtsSupported = false
    h.hlsSupported = false
    renderPlayer({ channel: channel({ url: 'http://example.test/live.ts' }) })
    await waitFor(() => expect(getVideo().getAttribute('src')).toContain('/stream-transcode'))
    expect(h.mpegtsPlayers).toHaveLength(0)
  })

  it('timestamps duplicados em excesso normalizam a mesma fonte antes de corromper a timeline', async () => {
    removeElectron()
    const { onPlay } = renderPlayer({ channel: channel({ url: 'http://example.test/unstable.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(1))
    const listener = h.logListeners[0]
    for (let i = 0; i < 200; i++) act(() => listener('warn', 'Dropping 1 audio frame due to dtsCorrection: -20000 ms overlap.'))
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(expect.stringContaining('/stream-transcode'))
    expect(onPlay).not.toHaveBeenCalled()
  })

  it.each([false, true])('buffer inicial de TS live encurta atraso sem buscar em VOD=%s', async vod => {
    renderPlayer({ channel: channel({ url: 'http://example.test/live.ts', ...(vod ? { catalog: { kind: 'movie' } } : {}) }) })
    await waitFor(() => expect(h.mpegtsPlayers).toHaveLength(1))
    const video = getVideo()
    expect(h.mpegtsPlayers[0].config).toMatchObject({ liveBufferLatencyChasing: !vod, liveBufferLatencyMaxLatency: 8, liveBufferLatencyMinRemain: 3 })
    Object.defineProperty(video, 'buffered', {
      configurable: true,
      value: { length: 1, start: () => 0, end: () => 24 },
    })
    fireEvent(video, new Event('loadeddata'))
    expect(video.currentTime).toBe(vod ? 0 : 21)
  })

  it('no erro busca fontes alternativas com o mesmo título e reproduz ao clicar', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 410 }) })
    const alt = channel({ id: 'globo-alt', source: 'fonte-b', url: 'http://alt.test/globo.m3u8' })
    vi.mocked(fetchChannels).mockResolvedValue({
      ok: true,
      total: 2,
      offset: 0,
      limit: 10,
      channels: [channel(), alt],
    })
    const { onClose, onPlay } = renderPlayer()
    await waitErrorPanel()
    const altBtn = await screen.findByRole('listitem')
    expect(altBtn).toHaveTextContent('Fonte B')
    fireEvent.click(altBtn)
    expect(onClose).toHaveBeenCalled()
    await waitFor(() => expect(onPlay).toHaveBeenCalledWith(alt, 'inline'))
  })
})

describe('VideoPlayer - filme com várias fontes', () => {
  const fontes = Array.from({ length: 9 }, (_, i) => channel({
    id: `vod_${i}`, source: `fonte-${i}`, url: `http://example.test/filme-${i}.mp4`, catalog: { kind: 'movie' },
  }))

  it('página HTML no lugar do vídeo passa para a próxima fonte sem abrir o player', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: true, status: 200, contentType: 'text/html; charset=utf-8' }) })
    const { onPlay } = renderPlayer({ channel: fontes[0], variants: fontes })
    await waitFor(() => expect(onPlay).toHaveBeenCalledWith(fontes[1], 'inline', fontes))
    expect(getVideo().getAttribute('src')).toBeNull()
  })

  it('na única fonte tenta mesmo com rótulo de página: o servidor pode só rotular mal', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: true, status: 200, contentType: 'text/html' }) })
    const { onPlay } = renderPlayer({ channel: fontes[0] })
    await waitFor(() => expect(getVideo().getAttribute('src')).toContain('filme-0.mp4'))
    expect(onPlay).not.toHaveBeenCalled()
  })
})

describe('VideoPlayer - caminho HLS', () => {
  it('probe ok abre hls.js com URL proxied e MANIFEST_PARSED marca playing', async () => {
    installElectron({
      streamProbe: vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        contentType: 'application/vnd.apple.mpegurl',
      }),
    })
    renderPlayer()
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const hls = h.hlsInstances[0]
    expect(hls.loadSource).toHaveBeenCalledWith(
      `iptv://stream?url=${encodeURIComponent('http://example.test/globo.m3u8')}`,
    )
    hls.levels = [
      { height: 720, bitrate: 2_000_000 },
      { height: 1080, bitrate: 5_000_000 },
    ]
    hls.emit('hlsManifestParsed', null, { levels: hls.levels })
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    expect(screen.getAllByText(/HTTP 200/).length).toBeGreaterThan(0)
  })

  it('só diz "Ao vivo" quando o vídeo anda, não no primeiro quadro nem no play', async () => {
    renderPlayer()
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const video = getVideo()
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    const advanceTo = (time: number) => {
      Object.defineProperty(video, 'currentTime', { configurable: true, value: time, writable: true })
      fireEvent(video, new Event('timeupdate'))
    }

    // O play() foi pedido, mas nada carregou ainda.
    fireEvent(video, new Event('play'))
    fireEvent(video, new Event('waiting'))
    expect(screen.getByText('Abrindo stream')).toBeInTheDocument()

    // Primeiro quadro pronto, tempo parado em zero.
    fireEvent(video, new Event('loadeddata'))
    expect(await screen.findByText('Carregando vídeo')).toBeInTheDocument()
    // O subtítulo diz o tipo do canal; quem afirma que está no ar é o selo.
    const pills = (label: string) => screen.queryAllByText(label).filter(el => el.classList.contains('uppercase'))
    expect(pills('Carregando').length).toBeGreaterThan(0)
    expect(pills('Ao vivo')).toHaveLength(0)
    advanceTo(0)
    expect(screen.getByText('Carregando vídeo')).toBeInTheDocument()

    advanceTo(0.5)
    expect(screen.queryByText('Carregando vídeo')).not.toBeInTheDocument()
    expect(pills('Ao vivo').length).toBeGreaterThan(0)

    // Travada no meio: avisa, e a pausa de quem assiste retira o aviso.
    fireEvent(video, new Event('waiting'))
    expect(await screen.findByText('Carregando vídeo')).toBeInTheDocument()
    fireEvent(video, new Event('pause'))
    expect(screen.queryByText('Carregando vídeo')).not.toBeInTheDocument()
  })

  it('LEVEL_SWITCHED atualiza bitrate e seletor de qualidade troca o nível', async () => {
    renderPlayer()
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const hls = h.hlsInstances[0]
    hls.levels = [
      { height: 720, bitrate: 800_000 },
      { height: 1080, bitrate: 5_000_000 },
    ]
    hls.emit('hlsManifestParsed', null, { levels: hls.levels })
    hls.emit('hlsLevelSwitched', null, { level: 1 })
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    expect(screen.getAllByText('5.0 Mbps').length).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole('button', { name: '720p' }))
    expect(hls.currentLevel).toBe(0)
    fireEvent.click(screen.getByRole('button', { name: 'Auto' }))
    expect(hls.currentLevel).toBe(-1)
  })

  it('lista as faixas de áudio do HLS, troca e leva a escolha ao próximo canal', async () => {
    const audioTracks = [{ name: 'Português', lang: 'pt' }, { name: 'Som original', lang: 'en' }]
    const { unmount } = renderPlayer()
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const open = (hls: (typeof h.hlsInstances)[number]) => act(() => {
      hls.emit('hlsManifestParsed', null, { levels: [] })
      hls.emit('hlsAudioTracksUpdated', null, { audioTracks })
      fireEvent(getVideo(), new Event('loadeddata'))
    })
    const hls = h.hlsInstances[0]
    open(hls)
    await waitPlaying()
    fireEvent.click(screen.getByRole('button', { name: 'Faixa de áudio' }))
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Inglês · Som original' }))
    expect(hls.audioTrack).toBe(1)
    act(() => hls.emit('hlsAudioTrackSwitching', null, { id: 1 }))
    fireEvent.click(screen.getByRole('button', { name: 'Faixa de áudio' }))
    expect(screen.getByRole('menuitemradio', { name: 'Inglês · Som original' })).toHaveAttribute('aria-checked', 'true')

    unmount()
    renderPlayer()
    await waitFor(() => expect(h.hlsInstances.length).toBe(2))
    open(h.hlsInstances[1])
    expect(h.hlsInstances[1].audioTrack).toBe(1)
    localStorage.removeItem('iptv_audio_track')
  })

  it('troca a faixa de áudio do DASH', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/live.mpd' }) })
    await waitFor(() => expect(h.dashPlayers).toHaveLength(1))
    const player = h.dashPlayers[0]
    const tracks = [{ index: 1, lang: 'pt', labels: [] }, { index: 2, lang: 'en', labels: [{ text: 'Original' }] }]
    player.getTracksFor.mockReturnValue(tracks)
    player.getCurrentTrackFor.mockReturnValue(tracks[0])
    act(() => { player.emit('dashStreamInitialized'); fireEvent(getVideo(), new Event('loadeddata')) })
    await waitPlaying()
    fireEvent.click(screen.getByRole('button', { name: 'Faixa de áudio' }))
    expect(screen.getByRole('menuitemradio', { name: 'Português' })).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Inglês · Original' }))
    expect(player.setCurrentTrack).toHaveBeenCalledWith(tracks[1])

    act(() => player.emit('dashStreamInitialized'))
    expect(player.setCurrentTrack).toHaveBeenCalledTimes(2)
    localStorage.removeItem('iptv_audio_track')
  })

  it('erro fatal do hls.js cai para relay HLS→TS com mpegts.js', async () => {
    renderPlayer()
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    h.hlsInstances[0].emit('hlsError', null, { fatal: true })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    expect(h.hlsInstances[0].destroy).toHaveBeenCalled()
  })

  it('erro não-fatal do hls.js não derruba o player', async () => {
    renderPlayer()
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    h.hlsInstances[0].emit('hlsError', null, { fatal: false })
    expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
  })
})

describe('VideoPlayer - caminho MPEG-TS e content-type override', () => {
  it('URL .ts abre mpegts.js e canplay marca playing', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/canal.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    const player = h.mpegtsPlayers[0]
    expect(player.attachMediaElement).toHaveBeenCalled()
    expect(player.load).toHaveBeenCalled()
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
  })

  it('erro do <video> durante playback MPEG-TS destrói o mpegts.js (sem cascade de appendBuffer)', async () => {
    // HTMLMediaElement.error != null: antes do H2 o append loop do mpegts.js
    // continuaria batendo em "error attribute is not null" e enchia o console.
    renderPlayer({ channel: channel({ url: 'http://example.test/canal.ts' }) })
    const player = await waitFor(() => {
      expect(h.mpegtsPlayers.length).toBe(1)
      return h.mpegtsPlayers[0]
    })
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    fireEvent(getVideo(), new Event('error'))
    await waitFor(() => {
      expect(player.teardownCalls).toEqual(['pause', 'unload', 'detachMediaElement', 'destroy'])
    })
  })

  it('flood de "pts overlapped" sinaliza canal degradado sem derrubar o playback', async () => {
    // O TSDemuxer dispara um warn por frame de áudio sobreposto; o dedup de
    // display do main mostra "[100x repetido]". Aqui emitimos o flood direto
    // no listener do LoggingControl do mpegts.js.
    renderPlayer({ channel: channel({ url: 'http://example.test/canal.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    expect(h.logListeners.length).toBe(1)
    const warn = '[TSDemuxer] > AAC: Detected pts overlapped, expected: 1ms, PES pts: 2ms'
    act(() => {
      for (let i = 0; i < 150; i++) h.logListeners[0]('warn', warn)
    })
    await waitFor(() => {
      expect(screen.getByText(/Stream degradado/)).toBeInTheDocument()
    })
    // Playback continua: nem painel de erro nem queda para o transcode.
    expect(h.mpegtsPlayers.length).toBe(1)
  })

  it('dispensar o aviso de degradação impede que o flood o reexiba', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/canal.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    const flood = () => act(() => {
      for (let i = 0; i < 150; i++) {
        h.logListeners[0]('warn', '[TSDemuxer] > AAC: pts overlapped')
      }
    })
    flood()
    await waitFor(() => expect(screen.getByText(/Stream degradado/)).toBeInTheDocument())
    fireEvent.click(screen.getByLabelText('Dispensar aviso de stream degradado'))
    expect(screen.queryByText(/Stream degradado/)).not.toBeInTheDocument()
    flood()
    expect(screen.queryByText(/Stream degradado/)).not.toBeInTheDocument()
  })

  it('trocar de canal remove o log listener e o error listener da carga anterior', async () => {
    // O <video> é o mesmo elemento entre cargas: sem cleanup, cada troca de
    // canal deixaria mais um listener de 'error' pendurado nele.
    const add = vi.spyOn(HTMLMediaElement.prototype, 'addEventListener')
    const remove = vi.spyOn(HTMLMediaElement.prototype, 'removeEventListener')
    const pendingErrorListeners = () =>
      add.mock.calls.filter(c => c[0] === 'error').length
      - remove.mock.calls.filter(c => c[0] === 'error').length

    const { switchChannel } = renderPlayer({ channel: channel({ url: 'http://example.test/a.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    expect(h.logListeners.length).toBe(1)
    // Absoluto não serve de baseline: o React registra os eventos de mídia
    // (que não borbulham) direto no elemento. O que importa é o delta.
    const baseline = pendingErrorListeners()

    switchChannel(channel({ id: 'c2', url: 'http://example.test/b.ts' }))
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(2))
    // Um listener por carga: o da carga anterior foi removido, não acumulado.
    expect(h.logListeners.length).toBe(1)
    expect(pendingErrorListeners()).toBe(baseline)
    add.mockRestore()
    remove.mockRestore()
  })

  it('avisos de pts overlapped abaixo do limiar não acionam degradação', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/canal.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    act(() => {
      for (let i = 0; i < 149; i++) {
        h.logListeners[0]('warn', '[TSDemuxer] > AAC: pts overlapped')
      }
    })
    expect(screen.queryByText(/Stream degradado/)).not.toBeInTheDocument()
  })

  it('erro do mpegts.js em URL .ts cai no transcode antes do erro final', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/canal.ts' }) })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    const player = h.mpegtsPlayers[0]
    player.emit('mpegtsError')
    // VA-API recusando o TS deixa o mpegts.js sem saída; o transcode reescreve
    // o stream em H.264+AAC e é a última chance antes do erro final.
    await waitFor(() => expect(getVideo().getAttribute('src')).toContain('mode=hls-transcode'))
    // Ordem exigida pelo mpegts.js: soltar mídia antes de liberar o estado.
    expect(player.teardownCalls).toEqual(['pause', 'unload', 'detachMediaElement', 'destroy'])
    fireEvent(getVideo(), new Event('error'))
    await waitErrorPanel()
    expect(screen.getAllByText(/MPEG-TS live/).length).toBeGreaterThan(0)
  })

  async function startConverted() {
    const player = renderPlayer({ channel: channel() })
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    h.dropsTrack.mockReturnValueOnce(true)
    h.hlsInstances[0].emit('hlsFragLoaded', 'event', { payload: new ArrayBuffer(8) })
    const video = getVideo()
    await waitFor(() => expect(video.getAttribute('src')).toContain('mode=hls-transcode'))
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    fireEvent(video, new Event('play'))
    fireEvent(video, new Event('loadeddata'))
    video.volume = 0.6
    fireEvent(video, new Event('volumechange'))
    return { video, player }
  }

  const leaveWindow = (video: HTMLVideoElement, state: DocumentVisibilityState = 'hidden', pausedAfterMs = 5) => {
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(state)
    const clock = vi.spyOn(performance, 'now').mockReturnValue(100_000)
    fireEvent(document, new Event('visibilitychange'))
    clock.mockReturnValue(100_000 + pausedAfterMs)
    Object.defineProperty(video, 'paused', { configurable: true, value: true })
    fireEvent(video, new Event('pause'))
    clock.mockRestore()
    return () => {
      visibility.mockReturnValue('visible')
      fireEvent(document, new Event('visibilitychange'))
      visibility.mockRestore()
    }
  }

  it.each([
    ['mudo e oculto: foi o Chromium, segue em silêncio', { muted: true, hidden: true }, true],
    ['mudo e oculto há tempo: foi quem assiste', { muted: true, hidden: true, afterMs: 5_000 }, false],
    ['com som e oculto: foi quem assiste', { muted: false, hidden: true }, false],
    ['mudo e na tela: foi quem assiste', { muted: true, hidden: false }, false],
  ])('canal convertido pelo FFmpeg pausado, %s', async (_name, { muted, hidden, afterMs }: { muted: boolean; hidden: boolean; afterMs?: number }, keepsPlaying) => {
    const { video } = await startConverted()
    video.muted = muted
    const play = vi.mocked(video.play).mockClear()
    const comeBack = leaveWindow(video, hidden ? 'hidden' : 'visible', afterMs)
    expect(play).toHaveBeenCalledTimes(keepsPlaying ? 1 : 0)
    expect([video.muted, video.volume]).toEqual(keepsPlaying ? [false, 0] : [muted, 0.6])
    comeBack()
    expect([video.muted, video.volume]).toEqual([muted, 0.6])
  })

  it.each([
    ['volume aumentado', (video: HTMLVideoElement) => { video.volume = 0.4 }, [false, 0.4]],
    ['volume aumentado e depois mudo', (video: HTMLVideoElement) => { video.volume = 0.4; video.muted = true }, [true, 0.4]],
    ['mudo pedido de novo', (video: HTMLVideoElement) => { video.muted = true }, [true, 0.6]],
  ])('canal convertido e mudo respeita o som escolhido com a janela oculta: %s', async (_name, choose, expected) => {
    const { video } = await startConverted()
    video.muted = true
    const comeBack = leaveWindow(video)
    choose(video)
    comeBack()
    expect([video.muted, video.volume]).toEqual(expected)
  })

  it('troca de canal com a janela oculta não leva o silêncio provisório nem muda o som depois', async () => {
    const { video, player } = await startConverted()
    video.muted = true
    fireEvent(video, new Event('volumechange'))
    const comeBack = leaveWindow(video)
    fireEvent(video, new Event('volumechange'))
    expect([video.muted, video.volume]).toEqual([false, 0])
    player.switchChannel(channel({ id: 'outro', name: 'Outro' }))
    expect([video.muted, video.volume]).toEqual([true, 0.6])
    video.muted = false
    video.volume = 0
    comeBack()
    expect([video.muted, video.volume]).toEqual([false, 0])
  })

  it('fechar o player com a janela oculta não deixa ouvinte de visibilidade', async () => {
    const { video, player } = await startConverted()
    const added = vi.spyOn(document, 'addEventListener')
    const removed = vi.spyOn(document, 'removeEventListener')
    const only = (spy: { mock: { calls: unknown[][] } }) => spy.mock.calls.filter(([type]) => type === 'visibilitychange').map(([, fn]) => fn)
    video.muted = true
    const comeBack = leaveWindow(video)
    expect(only(added)).toHaveLength(1)
    player.unmount()
    // A restauração e o vigia de pausa da carga: os dois saem com o player.
    expect(only(removed)).toEqual(expect.arrayContaining(only(added)))
    expect(only(removed).length).toBeGreaterThan(1)
    const play = vi.mocked(video.play).mockClear()
    comeBack()
    expect(play).not.toHaveBeenCalled()
    expect([video.muted, video.volume]).toEqual([true, 0.6])
  })

  it('primeiro segmento com faixa que o hls.js pula vai direto à conversão', async () => {
    renderPlayer({ channel: channel() })
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const hls = h.hlsInstances[0]
    h.dropsTrack.mockReturnValueOnce(true)
    hls.emit('hlsFragLoaded', 'event', { payload: new ArrayBuffer(8) })
    await waitFor(() => expect(getVideo().getAttribute('src')).toContain('mode=hls-transcode'))
    expect(hls.destroy).toHaveBeenCalled()
    expect(h.mpegtsPlayers).toHaveLength(0)
  })

  it('só o primeiro segmento é conferido, e o canal legível segue no hls.js', async () => {
    renderPlayer({ channel: channel() })
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const hls = h.hlsInstances[0]
    h.dropsTrack.mockClear()
    hls.emit('hlsFragLoaded', 'event', { payload: new ArrayBuffer(8) })
    hls.emit('hlsFragLoaded', 'event', { payload: new ArrayBuffer(8) })
    expect(h.dropsTrack).toHaveBeenCalledOnce()
    expect(hls.destroy).not.toHaveBeenCalled()
  })

  it('leva os headers ao probe e mantém contexto nos fallbacks HLS/TS/transcode', async () => {
    const headers = { 'User-Agent': 'Source UA', Referer: 'https://source.test', Cookie: 'sid=test' }
    const electron = installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: true, playbackContext: 'opaque-source' }) })
    renderPlayer({ channel: channel({ headers }) })
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    expect(electron.streamProbe).toHaveBeenCalledWith('http://example.test/globo.m3u8', headers)
    expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(expect.stringContaining('&context=opaque-source'))
    h.hlsInstances[0].emit('hlsError', 'event', { fatal: true })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    h.mpegtsPlayers[0].emit('mpegtsError')
    await waitFor(() => expect(getVideo().getAttribute('src')).toContain('mode=hls-transcode'))
    expect(getVideo().getAttribute('src')).toContain('&context=opaque-source')
    expect(getVideo().getAttribute('src')).not.toContain('sid=')
  })

  it('entrega as chaves ClearKey ao dash.js antes de iniciar o fluxo', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: true, playbackContext: 'dash-source' }) })
    const clear_keys = { '00112233445566778899aabbccddeeff': 'ffeeddccbbaa99887766554433221100' }
    renderPlayer({ channel: channel({ url: 'https://cdn.test/protegido.mpd', clear_keys }) })
    await waitFor(() => expect(h.dashPlayers.length).toBe(1))
    const player = h.dashPlayers[0]
    expect(player.setProtectionData).toHaveBeenCalledWith({
      'org.w3.clearkey': { clearkeys: { ABEiM0RVZneImaq7zN3u_w: '_-7dzLuqmYh3ZlVEMyIRAA' } },
    })
    expect(player.setProtectionData.mock.invocationCallOrder[0]).toBeLessThan(player.initialize.mock.invocationCallOrder[0])
  })

  it('fluxo DASH sem chave não configura proteção; chave malformada é ignorada', async () => {
    expect(clearKeyProtection(undefined)).toBeNull()
    expect(clearKeyProtection({})).toBeNull()
    expect(clearKeyProtection({ curta: 'ffeeddccbbaa99887766554433221100' })).toBeNull()
    expect(clearKeyProtection({ '00112233445566778899aabbccddeeff': 'zz' })).toBeNull()
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: true, playbackContext: 'dash-source' }) })
    renderPlayer({ channel: channel({ url: 'https://cdn.test/aberto.mpd' }) })
    await waitFor(() => expect(h.dashPlayers.length).toBe(1))
    expect(h.dashPlayers[0].setProtectionData).not.toHaveBeenCalled()
  })

  it('mantém a base DASH e encaminha manifest/segmentos com o contexto', async () => {
    const headers = { Referer: 'https://source.test' }
    const electron = installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: true, playbackContext: 'dash-source' }) })
    renderPlayer({ channel: channel({ url: 'https://cdn.test/manifest.mpd', headers }) })
    await waitFor(() => expect(h.dashPlayers.length).toBe(1))
    expect(electron.streamProbe).toHaveBeenCalledWith('https://cdn.test/manifest.mpd', headers)
    const player = h.dashPlayers[0]
    expect(player.initialize).toHaveBeenCalledWith(getVideo(), 'https://cdn.test/manifest.mpd', true)
    const intercept = player.addRequestInterceptor.mock.calls[0][0]
    expect((await intercept({ url: 'https://cdn.test/segment.m4s' })).url).toContain('&context=dash-source')
    expect((await intercept({ url: 'iptv://stream?url=a' })).url).toBe('iptv://stream?url=a')
  })

  it('rádio por MIME não passa pelo normalizador que exige vídeo', async () => {
    removeElectron()
    const { apiProbe } = await import('@/api/client')
    vi.mocked(apiProbe).mockResolvedValueOnce({ ok: true, status: 200, contentType: 'audio/mpeg' })
    renderPlayer({ channel: channel({ url: 'http://example.test/radio' }) })
    await waitFor(() => expect(getVideo().src).toContain('/hls-proxy'))
    expect(h.hlsInstances).toHaveLength(0)
  })

  it('codec rejeitado pelo MSE vai direto ao FFmpeg sem repetir o codec no relay TS', async () => {
    renderPlayer()
    await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
    h.hlsInstances[0].emit('hlsError', 'event', { fatal: true, details: 'bufferIncompatibleCodecsError' })
    await waitFor(() => expect(getVideo().src).toContain('mode=hls-transcode'))
    expect(h.mpegtsPlayers).toHaveLength(0)
  })

  it('MP4 com áudio sem imagem no Electron troca uma vez para FFmpeg', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/movie.mp4' }) })
    await waitFor(() => expect(getVideo().src).toContain('iptv://stream?url='))
    fireEvent.loadedData(getVideo())
    expect(getVideo().src).toContain('mode=hls-transcode')
    fireEvent.error(getVideo())
    await waitErrorPanel()
  })

  it('Content-Type video/mp4 sobrepõe extensão .ts e usa player nativo', async () => {
    installElectron({
      streamProbe: vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        contentType: 'video/mp4',
      }),
    })
    renderPlayer({ channel: channel({ url: 'http://example.test/canal.ts' }) })
    await waitFor(() => {
      expect(getVideo().getAttribute('src')).toContain('iptv://stream')
    })
    expect(h.mpegtsPlayers.length).toBe(0)
    // O endereço entra no <video> antes de o React desenhar a nota.
    expect((await screen.findAllByText(/detectado como Vídeo progressivo/)).length).toBeGreaterThan(0)
    Object.defineProperty(getVideo(), 'videoWidth', { value: 480 })
    fireEvent(getVideo(), new Event('canplay'))
    await waitPlaying()
  })

  it('finalUrl .ts do probe sobrepõe URL original .m3u8 e usa mpegts.js', async () => {
    installElectron({
      streamProbe: vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        contentType: 'application/octet-stream',
        finalUrl: 'http://origin.test/live/canal.ts',
      } satisfies StreamProbeResult),
    })
    renderPlayer({ channel: channel({ url: 'https://short.test/canal.m3u8' }) })
    await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
    expect(h.hlsInstances.length).toBe(0)
    expect(screen.getAllByText(/detectado como MPEG-TS live/).length).toBeGreaterThan(0)
  })

  it('kind desconhecido faz fallback mpegts → hls → nativo até o erro final', async () => {
    h.mpegtsSupported = false
    h.hlsSupported = false
    renderPlayer({ channel: channel({ url: 'http://example.test/canal/123' }), mpvAvailable: false })
    await waitFor(() => {
      expect(getVideo().getAttribute('src')).toContain('iptv://stream')
    })
    fireEvent(getVideo(), new Event('error'))
    await waitErrorPanel()
    expect(screen.getByText(/player externo/)).toBeInTheDocument()
  })
})

describe('VideoPlayer - caminho DASH', () => {
  it('o primeiro quadro marca playing, com a URL direta primeiro', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/live.mpd' }) })
    await waitFor(() => expect(h.dashPlayers.length).toBe(1))
    const player = h.dashPlayers[0]
    expect(player.initialize).toHaveBeenCalledWith(
      expect.anything(),
      'http://example.test/live.mpd',
      true,
    )
    // Contrato da migração dash.js 4 → 5: stableBufferTime foi removido;
    // o v5 só honra bufferTimeDefault. Garantir o nome evita o default
    // silencioso e preserva os 20 s planejados para o relay local.
    expect(player.updateSettings).toHaveBeenCalledWith(
      expect.objectContaining({
        streaming: expect.objectContaining({
          buffer: expect.objectContaining({
            bufferTimeDefault: 20,
            bufferTimeAtTopQuality: 30,
            bufferToKeep: 30,
          }),
        }),
      }),
    )
    player.emit('dashStreamInitialized')
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
  })

  it('DASH com ClearKey preserva a chave na segunda tentativa pelo proxy', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/live.mpd', clear_keys: { '00000000000000000000000000000001': '00000000000000000000000000000002' } }) })
    await waitFor(() => expect(h.dashPlayers.length).toBe(1))
    h.dashPlayers[0].emit('dashError')
    await waitFor(() => expect(h.dashPlayers.length).toBe(2))
    expect(h.dashPlayers[1].initialize).toHaveBeenCalledWith(
      expect.anything(),
      `iptv://stream?url=${encodeURIComponent('http://example.test/live.mpd')}`,
      true,
    )
    h.dashPlayers[1].emit('dashPlaybackError')
    await waitErrorPanel()
    expect(screen.getByText(/DRM/)).toBeInTheDocument()
    expect(h.dashPlayers[0].destroy).toHaveBeenCalled()
  })

  it('erro de keySystem falha direto, sem retry pelo proxy', async () => {
    renderPlayer({ channel: channel({ url: 'http://example.test/live.mpd' }) })
    await waitFor(() => expect(h.dashPlayers.length).toBe(1))
    h.dashPlayers[0].emit('dashError', { error: { message: 'Key system access denied!' } })
    await waitErrorPanel()
    expect(screen.getByText(/Widevine/)).toBeInTheDocument()
    expect(h.dashPlayers.length).toBe(1)
  })

  it('estouro dentro de initialize() não escapa e o fallback continua', async () => {
    // Regressão: destroy() de um player não inicializado lança string crua. Sem
    // guarda, a exceção subia pelo catch do tryDash, virava unhandled rejection
    // sem stack e o canal ficava preto — era o estado do app ao abrir com um MPD
    // no topo do histórico.
    h.dashInitializeThrows = true
    renderPlayer({ channel: channel({ url: 'http://example.test/live.mpd' }) })
    await waitFor(() => expect(getVideo().src).toContain('mode=hls-transcode'))
    expect(h.dashPlayers).toHaveLength(1)
  })
})

describe('VideoPlayer - modo mpv', () => {
  it('entrega o stream ao mpv e mostra estado dedicado', async () => {
    const electron = installElectron()
    renderPlayer({ mode: 'mpv' })
    await waitFor(() => expect(electron.mpvPlay).toHaveBeenCalledWith('http://example.test/globo.m3u8', 'Globo HD', undefined, true))
    expect(await screen.findByText('Reproduzindo no mpv')).toBeInTheDocument()
    expect(screen.getAllByText('mpv abriu em uma janela externa').length).toBeGreaterThan(0)
  })

  it('falha do mpv mostra erro e botão de voltar ao player interno', async () => {
    installElectron({ mpvPlay: vi.fn().mockResolvedValue({ ok: false, error: 'mpv não instalado' }) })
    const { onSwitchMode } = renderPlayer({ mode: 'mpv' })
    expect(await screen.findByText('mpv não abriu')).toBeInTheDocument()
    expect(screen.getByText(/mpv não instalado/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Voltar ao player interno' }))
    expect(onSwitchMode).toHaveBeenCalledWith('inline')
  })

  it('sem API Electron o modo mpv vira controle remoto via backend', async () => {
    removeElectron()
    const { apiPlay } = await import('@/api/client')
    let resolvePlay!: () => void
    vi.mocked(apiPlay).mockImplementationOnce(() => new Promise(resolve => {
      resolvePlay = resolve
    }))
    renderPlayer({ mode: 'mpv' })
    await waitFor(() => expect(vi.mocked(apiPlay)).toHaveBeenCalledWith('http://example.test/globo.m3u8', 'Globo HD', true))
    await act(async () => {
      resolvePlay()
    })
    expect((await screen.findAllByText(/mpv abriu no desktop/)).length).toBeGreaterThan(0)
  })
})

describe('VideoPlayer - controles, atalhos e drawer', () => {
  async function renderPlaying(opts: Parameters<typeof renderPlayer>[0] = {}) {
    const utils = renderPlayer(opts)
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    h.hlsInstances[0].emit('hlsManifestParsed', null, { levels: [] })
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    return utils
  }

  it('Escape fecha o player; M alterna mudo; F pede fullscreen', async () => {
    const { onClose } = await renderPlaying()
    const video = getVideo()

    fireEvent.keyDown(window, { key: 'm' })
    expect(video.muted).toBe(true)
    expect(localStorage.getItem('iptv_muted')).toBe('1')
    fireEvent.keyDown(window, { key: 'M' })
    expect(video.muted).toBe(false)

    fireEvent.keyDown(window, { key: 'f' })
    const container = document.getElementById('player-container') as HTMLElement & {
      requestFullscreen: ReturnType<typeof vi.fn>
    }
    expect(container.requestFullscreen).toHaveBeenCalled()

    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onClose).toHaveBeenCalled()
  })

  it('setas ajustam volume e persistem em localStorage', async () => {
    localStorage.setItem('iptv_volume', '0.5')
    await renderPlaying()
    fireEvent.keyDown(window, { key: 'ArrowUp' })
    expect(getVideo().volume).toBeCloseTo(0.6)
    expect(localStorage.getItem('iptv_volume')).toBe('0.6')
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    expect(getVideo().volume).toBeCloseTo(0.4)
  })

  it('setas laterais navegam dez segundos na timeline', async () => {
    await renderPlaying()
    const video = getVideo()
    Object.defineProperty(video, 'duration', { configurable: true, value: 120 })
    video.currentTime = 50
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(video.currentTime).toBe(60)
    fireEvent.keyDown(window, { key: 'ArrowLeft' })
    expect(video.currentTime).toBe(50)
  })

  it('"?" abre e Escape fecha o painel de atalhos sem fechar o player', async () => {
    const { onClose } = await renderPlaying()
    fireEvent.keyDown(window, { key: '?' })
    expect(screen.getByRole('dialog', { name: 'Atalhos de teclado' })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog', { name: 'Atalhos de teclado' })).not.toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('slider de volume dispara handleVolume e desmuta quando volume > 0', async () => {
    await renderPlaying()
    const video = getVideo()
    act(() => { video.muted = true })
    act(() => {
      fireEvent.change(screen.getByLabelText('Volume'), { target: { value: '0.8' } })
    })
    expect(video.volume).toBeCloseTo(0.8)
    expect(video.muted).toBe(false)
  })

  it('espaço alterna play/pause fora de inputs', async () => {
    await renderPlaying()
    const video = getVideo()
    const playSpy = vi.mocked(window.HTMLMediaElement.prototype.play)
    playSpy.mockClear()
    fireEvent.keyDown(window, { key: ' ' })
    expect(playSpy).toHaveBeenCalled()
    Object.defineProperty(video, 'paused', { configurable: true, get: () => false })
    fireEvent.keyDown(window, { key: ' ' })
    expect(vi.mocked(window.HTMLMediaElement.prototype.pause)).toHaveBeenCalled()
  })

  it('drawer abre pelo hambúrguer, mostra variantes e troca de fonte', async () => {
    const base = channel()
    const variant: ChannelVariant = {
      ...channel({ id: 'globo-sd', source: 'fonte-b', quality: 'SD', url: 'http://example.test/globo-sd.m3u8' }),
    }
    const variants = [base as ChannelVariant, variant]
    const { onPlay, onSwitchMode } = await renderPlaying({ variants })

    // HUB-09: a fonte que toca mostra a resolução real, e o nome é legível.
    const video = getVideo()
    Object.defineProperty(video, 'videoHeight', { configurable: true, value: 1080 })
    fireEvent(video, new Event('resize'))
    fireEvent.click(screen.getByLabelText('Abrir/fechar painel do canal'))
    expect(screen.getByText('Fontes & qualidade')).toBeInTheDocument()
    expect(screen.getByText('ATUAL')).toBeInTheDocument()
    expect(screen.getByText('Fonte A · 1080p')).toBeInTheDocument()
    expect(screen.queryByText(/fonte-a/)).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Fonte B/ }))
    expect(onPlay).toHaveBeenCalledWith(variant, 'inline', variants)

    fireEvent.click(screen.getByRole('button', { name: 'Abrir no mpv' }))
    expect(onSwitchMode).toHaveBeenCalledWith('mpv')
  })

  it('Escape com drawer aberto fecha só o drawer', async () => {
    const { onClose } = await renderPlaying()
    fireEvent.click(screen.getByLabelText('Abrir/fechar painel do canal'))
    const aside = document.querySelector('aside')
    expect(aside?.getAttribute('aria-hidden')).toBe('false')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(aside?.getAttribute('aria-hidden')).toBe('true')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('Tab dentro do dialog mantém o foco preso nos elementos focáveis', async () => {
    await renderPlaying()
    const container = document.getElementById('player-container') as HTMLElement
    fireEvent.keyDown(container, { key: 'Tab' })
    fireEvent.keyDown(container, { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBeInstanceOf(HTMLElement)
  })

  it('botão de fechar no topo chama onClose', async () => {
    const { onClose } = await renderPlaying()
    fireEvent.click(screen.getByLabelText('Fechar player'))
    expect(onClose).toHaveBeenCalled()
  })
})

describe('VideoPlayer - failover automático entre fontes', () => {
  const variantes = (): ChannelVariant[] => ([
    channel({ id: 'espn3-a', source: 'br-billy-krek' }),
    channel({ id: 'espn3-b', source: 'br-iptv-com' }),
  ] as ChannelVariant[])

  it('fonte bloqueada por 403 dispara a próxima sem mostrar erro', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 403 }) })
    const vars = variantes()
    const { onPlay } = renderPlayer({ channel: vars[0] as Channel, variants: vars })

    await waitFor(() => expect(onPlay).toHaveBeenCalledWith(vars[1], 'inline', vars))
    expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
  })

  it('sonda pendurada não prende o player em "Validando origem" (HUB-03)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      // Reprodução do SITE-01: a IPC stream:probe nunca respondia.
      installElectron({ streamProbe: vi.fn().mockReturnValue(new Promise(() => {})) })
      const vars = variantes()
      const { onPlay } = renderPlayer({ channel: vars[0] as Channel, variants: vars })
      expect(await screen.findByText('Validando origem')).toBeInTheDocument()
      await act(async () => { await vi.advanceTimersByTimeAsync(PROBE_RENDERER_TIMEOUT_MS) })
      await waitFor(() => expect(onPlay).toHaveBeenCalledWith(vars[1], 'inline', vars))
    } finally {
      vi.useRealTimers()
    }
  })

  it('esgotadas as fontes, mostra erro citando quantas foram tentadas', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 403 }) })
    const vars = variantes()
    const { onPlay } = renderPlayer({ channel: vars[0] as Channel, variants: [vars[0]] })

    await waitErrorPanel()
    expect(onPlay).not.toHaveBeenCalled()
  })

  it('canal sem variantes vai direto ao erro', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 403 }) })
    const { onPlay } = renderPlayer()

    await waitErrorPanel()
    expect(onPlay).not.toHaveBeenCalled()
  })
})

describe('VideoPlayer - zapping, mini-player e continuar assistindo', () => {
  async function startHls(opts: Parameters<typeof renderPlayer>[0] = {}) {
    const view = renderPlayer(opts)
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    return view
  }

  it('troca de canal pelos botões e pelo teclado e volta ao último canal', async () => {
    const onZap = vi.fn()
    const onLastChannel = vi.fn()
    await startHls({ props: { onZap, onLastChannel } })
    fireEvent.click(screen.getByRole('button', { name: 'Canal anterior' }))
    fireEvent.click(screen.getByRole('button', { name: 'Próximo canal' }))
    fireEvent.keyDown(window, { key: 'PageDown' })
    fireEvent.keyDown(window, { key: 'ChannelUp' })
    expect(onZap.mock.calls.map(call => call[0])).toEqual([-1, 1, 1, -1])
    fireEvent.click(screen.getByRole('button', { name: 'Voltar ao último canal' }))
    fireEvent.keyDown(window, { key: 'Backspace' })
    expect(onLastChannel).toHaveBeenCalledTimes(2)
  })

  it('sem lista de zapping não mostra os botões nem captura PageUp', async () => {
    await startHls()
    expect(screen.queryByRole('button', { name: 'Próximo canal' })).not.toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'PageUp' })
    expect(screen.getByRole('dialog', { name: /player/i })).toBeInTheDocument()
  })

  it('mini-player não prende o teclado e tem controles compactos', async () => {
    const onToggleMinimize = vi.fn()
    const onZap = vi.fn()
    const { onClose } = await startHls({ props: { minimized: true, onToggleMinimize, onZap } })
    const dialog = screen.getByRole('dialog', { name: /player/i })
    expect(dialog).toHaveAttribute('data-minimized', 'true')
    expect(dialog).not.toHaveAttribute('aria-modal')
    fireEvent.keyDown(window, { key: 'Escape' })
    fireEvent.keyDown(window, { key: 'PageDown' })
    fireEvent.keyDown(dialog, { key: 'Tab' })
    expect(onClose).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: /abrir\/fechar painel/i })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Próximo canal' }))
    fireEvent.click(screen.getByRole('button', { name: 'Canal anterior' }))
    expect(onZap).toHaveBeenCalledTimes(2)
    fireEvent.click(screen.getByRole('button', { name: 'Pausar' }))
    fireEvent.click(screen.getByRole('button', { name: 'Alternar mudo' }))
    fireEvent.click(screen.getByRole('button', { name: 'Expandir player' }))
    expect(onToggleMinimize).toHaveBeenCalled()
  })

  it('mini-player mostra erro compacto com acesso às opções', async () => {
    const onToggleMinimize = vi.fn()
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 404 }) })
    renderPlayer({ props: { minimized: true, onToggleMinimize } })
    expect(await screen.findByText('Fonte indisponível')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ver opções' }))
    expect(onToggleMinimize).toHaveBeenCalled()
  })

  it('minimizar a partir da tela cheia sai da tela cheia', async () => {
    const exit = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(document, 'exitFullscreen', { configurable: true, value: exit })
    Object.defineProperty(document, 'fullscreenElement', { configurable: true, get: () => document.body })
    const onToggleMinimize = vi.fn()
    const view = renderPlayer({ props: { onToggleMinimize } })
    fireEvent.click(screen.getByRole('button', { name: 'Minimizar player' }))
    expect(onToggleMinimize).toHaveBeenCalled()
    view.rerender(
      <AppContext.Provider value={makeAppContext()}>
        <VideoPlayer channel={view.channel} mode="inline" onClose={view.onClose} onSwitchMode={view.onSwitchMode} onPlay={view.onPlay} minimized onToggleMinimize={onToggleMinimize} />
      </AppContext.Provider>,
    )
    expect(exit).toHaveBeenCalled()
  })

  it('Picture-in-Picture entra e sai pelo botão (API padrão)', async () => {
    Object.defineProperty(document, 'pictureInPictureEnabled', { configurable: true, value: true })
    const exitPictureInPicture = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(document, 'exitPictureInPicture', { configurable: true, value: exitPictureInPicture })
    let pipElement: Element | null = null
    Object.defineProperty(document, 'pictureInPictureElement', { configurable: true, get: () => pipElement })
    const request = vi.fn().mockResolvedValue({})
    Object.defineProperty(HTMLVideoElement.prototype, 'requestPictureInPicture', { configurable: true, value: request })
    try {
      await startHls()
      const video = getVideo()
      expect(video).toHaveAttribute('autopictureinpicture')
      fireEvent.click(screen.getByRole('button', { name: 'Picture-in-Picture' }))
      expect(request).toHaveBeenCalled()
      pipElement = video
      fireEvent(video, new Event('enterpictureinpicture'))
      fireEvent.click(screen.getByRole('button', { name: 'Sair do Picture-in-Picture' }))
      expect(exitPictureInPicture).toHaveBeenCalled()
      pipElement = null
      fireEvent(video, new Event('leavepictureinpicture'))
      expect(screen.getByRole('button', { name: 'Picture-in-Picture' })).toHaveAttribute('aria-pressed', 'false')
    } finally {
      Object.defineProperty(document, 'pictureInPictureEnabled', { configurable: true, value: false })
      delete (HTMLVideoElement.prototype as { requestPictureInPicture?: unknown }).requestPictureInPicture
    }
  })

  describe('HLS no iPhone', () => {
    const HEVC_TS = '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=2,CODECS="hev1.1.6.L93.B0,mp4a.40.2"\nv.m3u8\n'
    const AVC = '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=2,CODECS="avc1.640028,mp4a.40.2"\nv.m3u8\n'
    const proxied = `/hls-proxy?url=${encodeURIComponent('http://example.test/globo.m3u8')}`

    function asIphone(manifest: string) {
      removeElectron()
      vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Mozilla/5.0 (iPhone; CPU iPhone OS 18_6)')
      vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockReturnValue('maybe')
      const fetchMock = vi.fn(async () => new Response(manifest))
      vi.stubGlobal('fetch', fetchMock)
      return fetchMock
    }

    afterEach(() => {
      vi.unstubAllGlobals()
      vi.restoreAllMocks()
      localStorage.clear()
    })

    it('HEVC em MPEG-TS vai direto à cópia do servidor, sem passar pelo player nativo', async () => {
      const fetchMock = asIphone(HEVC_TS)
      renderPlayer()
      await waitFor(() => expect(getVideo().getAttribute('src')).toContain('/stream-transcode'))
      expect(fetchMock).toHaveBeenCalledWith(proxied, expect.anything())
      expect(h.hlsInstances).toHaveLength(0)
    })

    it('sonda sem CORS repete só a inspeção no servidor e deixa o vídeo nativo direto', async () => {
      const fetchMock = asIphone(AVC)
      fetchMock.mockRejectedValueOnce(new TypeError('CORS'))
      const url = 'https://safari.test/live.m3u8'
      renderPlayer({ channel: channel({ url }) })
      await waitFor(() => expect(getVideo().src).toBe(url))
      expect(fetchMock).toHaveBeenNthCalledWith(1, url, expect.objectContaining({ credentials: 'same-origin', referrerPolicy: 'no-referrer' }))
      expect(fetchMock).toHaveBeenNthCalledWith(2, `/hls-proxy?url=${encodeURIComponent(url)}`, expect.anything())
    })

    it('HLS nativo não força CORS e repete pelo proxy antes do MSE', async () => {
      asIphone(AVC)
      const url = 'https://apple.test/live.m3u8'
      renderPlayer({ channel: channel({ url }) })
      await waitFor(() => expect(getVideo().src).toBe(url))
      expect(getVideo()).not.toHaveAttribute('crossorigin')
      fireEvent.error(getVideo())
      await waitFor(() => expect(getVideo().getAttribute('src')).toBe(`/hls-proxy?url=${encodeURIComponent(url)}`))
      expect(h.hlsInstances).toHaveLength(0)
    })

    it('passa do HLS nativo pelo proxy e hls.js até o aviso de normalização e o erro final', async () => {
      asIphone(AVC)
      const url = 'https://cascade.test/live.m3u8'
      const proxy = `/hls-proxy?url=${encodeURIComponent(url)}`
      renderPlayer({ channel: channel({ url }) })
      await waitFor(() => expect(getVideo().src).toBe(url))
      fireEvent.error(getVideo())
      await waitFor(() => expect(getVideo()).toHaveAttribute('src', proxy))
      fireEvent.error(getVideo())
      await waitFor(() => expect(h.hlsInstances[0]?.loadSource).toHaveBeenCalledWith(proxy))
      act(() => h.hlsInstances[0].emit('hlsError', 'event', { fatal: true }))
      expect((await screen.findAllByText(/reprodução normalizada em HLS/))[0]).toBeVisible()
      expect(getVideo().src).toContain('/stream-transcode')
      fireEvent.error(getVideo())
      await waitFor(() => expect(h.hlsInstances[1]?.loadSource).toHaveBeenCalledWith(expect.stringContaining('/stream-transcode')))
      act(() => h.hlsInstances[1].emit('hlsError', 'event', { fatal: true }))
      await waitErrorPanel()
      expect(screen.getByText('Fonte indisponível')).toBeVisible()
    })

    it('H.264 segue no player nativo pela origem', async () => {
      asIphone(AVC)
      renderPlayer()
      await waitFor(() => expect(getVideo().getAttribute('src')).toBe(proxied))
    })

    it('tocando só o áudio, troca para a normalização do servidor', async () => {
      // Playlist de mídia não declara codec: só o contador de quadros acusa.
      asIphone('#EXTM3U\n#EXTINF:6,\nseg1.ts\n')
      localStorage.setItem('iptv_native_frame_counter', '1')
      renderPlayer()
      await waitFor(() => expect(getVideo().getAttribute('src')).toBe(proxied))
      const video = getVideo()
      Object.defineProperty(video, 'videoHeight', { configurable: true, value: 720 })
      Object.defineProperty(video, 'getVideoPlaybackQuality', { configurable: true, value: () => ({ totalVideoFrames: 0 }) })
      vi.useFakeTimers()
      try {
        fireEvent(video, new Event('loadeddata'))
        Object.defineProperty(video, 'currentTime', { configurable: true, writable: true, value: 6 })
        act(() => { vi.advanceTimersByTime(1100) })
      } finally {
        vi.useRealTimers()
      }
      await waitFor(() => expect(getVideo().getAttribute('src')).toContain('/stream-transcode'))
    })
  })

  it('no iPhone usa o modo de apresentação do WebKit para PiP e tela cheia', async () => {
    const proto = HTMLVideoElement.prototype as unknown as Record<string, unknown>
    const setMode = vi.fn(function (this: Record<string, unknown>, mode: string) { this.webkitPresentationMode = mode })
    proto.webkitSupportsPresentationMode = () => true
    proto.webkitSetPresentationMode = setMode
    proto.webkitEnterFullscreen = vi.fn()
    const requestFullscreen = HTMLElement.prototype.requestFullscreen
    Object.defineProperty(HTMLElement.prototype, 'requestFullscreen', { configurable: true, value: undefined })
    try {
      await startHls()
      const video = getVideo()
      fireEvent.click(screen.getByRole('button', { name: 'Picture-in-Picture' }))
      expect(setMode).toHaveBeenLastCalledWith('picture-in-picture')
      fireEvent(video, new Event('webkitpresentationmodechanged'))
      fireEvent.click(screen.getByRole('button', { name: 'Sair do Picture-in-Picture' }))
      expect(setMode).toHaveBeenLastCalledWith('inline')
      fireEvent.click(screen.getByRole('button', { name: 'Tela cheia' }))
      expect(proto.webkitEnterFullscreen).toHaveBeenCalled()
    } finally {
      delete proto.webkitSupportsPresentationMode
      delete proto.webkitSetPresentationMode
      delete proto.webkitEnterFullscreen
      Object.defineProperty(HTMLElement.prototype, 'requestFullscreen', { configurable: true, value: requestFullscreen })
    }
  })

  it('no app da Tela de Início do iPhone explica que o PiP só funciona no Safari', async () => {
    const nav = navigator as Navigator & { standalone?: boolean }
    const userAgent = vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Mozilla/5.0 (iPhone; CPU iPhone OS 18_6)')
    Object.defineProperty(nav, 'standalone', { configurable: true, value: true })
    try {
      renderPlayer()
      expect(screen.getByText(/Picture-in-Picture não funciona no app da Tela de Início/)).toBeInTheDocument()
    } finally {
      userAgent.mockRestore()
      delete (nav as { standalone?: boolean }).standalone
    }
  })

  it('autoplay bloqueado toca mudo e oferece Ativar som', async () => {
    const play = vi.spyOn(HTMLMediaElement.prototype, 'play')
      .mockRejectedValueOnce(Object.assign(new Error('gesto'), { name: 'NotAllowedError' }))
      .mockResolvedValue(undefined)
    try {
      await startHls()
      const hls = h.hlsInstances[0]
      hls.emit('hlsManifestParsed', null, { levels: [] })
      const unmute = await screen.findByRole('button', { name: 'Ativar som' })
      expect(getVideo().muted).toBe(true)
      fireEvent.click(unmute)
      expect(getVideo().muted).toBe(false)
      expect(localStorage.getItem('iptv_muted')).toBe('0')
      expect(screen.queryByRole('button', { name: 'Ativar som' })).not.toBeInTheDocument()
    } finally {
      play.mockRestore()
    }
  })

  it('toque no vídeo mostra os controles em vez de pausar', async () => {
    const matchMedia = window.matchMedia
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: (query: string) => ({
        matches: query === '(hover: none)', media: query, addEventListener: () => {}, removeEventListener: () => {},
      }),
    })
    try {
      await startHls()
      const video = getVideo()
      const bar = () => screen.getByRole('button', { name: 'Alternar mudo' }).parentElement!
      expect(bar()).toHaveClass('opacity-100')
      fireEvent.click(video)
      expect(bar()).toHaveClass('opacity-0')
      fireEvent.click(video)
      expect(bar()).toHaveClass('opacity-100')
      expect(screen.queryByRole('button', { name: 'Continuar' })).not.toBeInTheDocument()
    } finally {
      Object.defineProperty(window, 'matchMedia', { configurable: true, value: matchMedia })
    }
  })

  /** Simula a tela: `touch` liga `(hover: none)`; `portrait` liga o layout em pé. */
  async function withScreen(screen_: { touch?: boolean; portrait?: boolean; narrow?: boolean }, run: () => Promise<void>) {
    const matchMedia = window.matchMedia
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: (query: string) => ({
        matches: (query === '(hover: none)' && Boolean(screen_.touch))
          || (query.includes('orientation: portrait') && Boolean(screen_.portrait))
          || (query === '(max-width: 639px)' && Boolean(screen_.narrow)),
        media: query, addEventListener: () => {}, removeEventListener: () => {},
      }),
    })
    try {
      await run()
    } finally {
      Object.defineProperty(window, 'matchMedia', { configurable: true, value: matchMedia })
    }
  }

  it('controles escondidos não recebem toque: a barra do topo fica invisível', async () => {
    await withScreen({ touch: true }, async () => {
      await startHls()
      const top = () => screen.getByRole('button', { name: 'Fechar player' }).parentElement!
      expect(top()).not.toHaveClass('invisible')
      fireEvent.click(getVideo())
      expect(top()).toHaveClass('invisible', 'opacity-0')
      fireEvent.click(getVideo())
      expect(top()).not.toHaveClass('invisible')
    })
  })

  it('em pé: vídeo no topo e as informações do canal abaixo, sem gaveta', async () => {
    await withScreen({ touch: true, portrait: true }, async () => {
      const ch = channel()
      const outra = { ...ch, id: 'outra', source: 'fonte-b' }
      const { onPlay } = await startHls({ channel: ch, variants: [ch, outra] })
      expect(document.getElementById('player-container')).toHaveAttribute('data-layout', 'stage')
      const info = screen.getByRole('region', { name: 'Informações do canal' })
      expect(within(info).getByRole('heading', { level: 2 })).toHaveTextContent(ch.title)
      expect(screen.queryByRole('button', { name: 'Abrir/fechar painel do canal' })).not.toBeInTheDocument()
      expect(getVideo().closest('main')).toHaveClass('aspect-video', 'flex-none')
      const fontes = within(info).getAllByRole('button').filter(b => b.getAttribute('tabindex') === '0')
      expect(fontes.length).toBeGreaterThan(0)
      fireEvent.click(within(info).getAllByRole('button').find(b => !b.hasAttribute('aria-current') && b.textContent?.includes('HD'))!)
      expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'outra' }), 'inline', expect.any(Array))
    })
  })

  it('em pé: os canais vizinhos ficam abaixo do vídeo e trocam de canal sem sair do player', async () => {
    await withScreen({ touch: true, portrait: true }, async () => {
      const ch = channel()
      const card = (id: string, name: string, extra: Partial<ChannelGroup> = {}): ChannelGroup => ({
        ...channelToGroup({ ...ch, id, title: name }), ...extra,
      })
      const duas = card('multi-a', 'Duas Fontes')
      const neighbours = [
        card('antes', 'Canal Antes'),
        card(ch.id, ch.title),
        card('depois', 'Canal Depois'),
        { ...duas, key: 'multi', variant_count: 2, variants: [duas.primary, { ...duas.primary, id: 'multi-b' }] },
      ]
      const { onPlay } = await startHls({ channel: ch, props: { neighbours } })
      const others = within(screen.getByRole('region', { name: 'Informações do canal' }))
        .getByRole('region', { name: 'Outros canais' })
      // Começa pelo próximo da lista, dá a volta e não repete o canal em tela.
      expect(within(others).getAllByRole('button').map(button => button.getAttribute('aria-label'))).toEqual([
        'Assistir Canal Depois', 'Assistir Duas Fontes', 'Assistir Canal Antes',
      ])

      fireEvent.click(within(others).getByRole('button', { name: 'Assistir Canal Depois' }))
      expect(onPlay).toHaveBeenLastCalledWith(
        expect.objectContaining({ id: 'depois', card_name: 'Canal Depois' }), 'inline', undefined,
      )
      fireEvent.click(within(others).getByRole('button', { name: 'Assistir Duas Fontes' }))
      expect(onPlay).toHaveBeenLastCalledWith(
        expect.objectContaining({ id: 'multi-a' }), 'inline',
        [expect.objectContaining({ id: 'multi-a' }), expect.objectContaining({ id: 'multi-b' })],
      )
    })
  })

  it('sem lista de origem, ou só com o canal em tela, não mostra vizinhos', async () => {
    await withScreen({ touch: true, portrait: true }, async () => {
      const ch = channel()
      await startHls({ channel: ch, props: { neighbours: [channelToGroup(ch)] } })
      expect(screen.queryByRole('region', { name: 'Outros canais' })).not.toBeInTheDocument()
    })
  })

  it('deitado ou no desktop o layout segue em tela cheia, com a gaveta', async () => {
    await withScreen({ touch: true }, async () => {
      await startHls()
      expect(document.getElementById('player-container')).not.toHaveAttribute('data-layout')
      expect(screen.queryByRole('region', { name: 'Informações do canal' })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Abrir/fechar painel do canal' })).toBeInTheDocument()
    })
  })

  it('mini-player no celular é uma barra: toca para expandir, pausa e fecha', async () => {
    await withScreen({ touch: true, narrow: true }, async () => {
      const onToggleMinimize = vi.fn()
      // A barra não tem botão de mudo; `startHls` espera por ele.
      const { onClose } = renderPlayer({ props: { minimized: true, onToggleMinimize, onZap: vi.fn() } })
      await waitFor(() => expect(h.hlsInstances.length).toBe(1))
      expect(screen.getByRole('button', { name: 'Expandir player' })).toHaveTextContent('Abrindo…')
      fireEvent(getVideo(), new Event('loadeddata'))
      await screen.findByRole('button', { name: 'Pausar' })
      const container = document.getElementById('player-container')!
      expect(container).toHaveAttribute('data-dock', 'true')
      expect(container).toHaveClass('h-16', 'z-40')
      expect(getVideo().closest('main')).toHaveClass('w-28')
      // A barra tem um só jogo de botões: nada dos controles sobre o vídeo.
      expect(screen.queryByRole('button', { name: 'Canal anterior' })).not.toBeInTheDocument()
      expect(screen.getAllByRole('button', { name: 'Fechar player' })).toHaveLength(1)
      // No jsdom o vídeo está parado: o botão da barra chama `play()`.
      const play = vi.spyOn(getVideo(), 'play').mockResolvedValue(undefined)
      fireEvent.click(screen.getByRole('button', { name: 'Pausar' }))
      expect(play).toHaveBeenCalledTimes(1)
      play.mockRestore()
      fireEvent.click(getVideo())
      fireEvent.click(screen.getByRole('button', { name: 'Expandir player' }))
      expect(onToggleMinimize).toHaveBeenCalledTimes(2)
      fireEvent.click(screen.getByRole('button', { name: 'Fechar player' }))
      expect(onClose).toHaveBeenCalledTimes(1)
    })
  })

  it('mini-player em tela larga segue como cartão de vídeo', async () => {
    await withScreen({ touch: true }, async () => {
      await startHls({ props: { minimized: true, onToggleMinimize: vi.fn() } })
      const container = document.getElementById('player-container')!
      expect(container).not.toHaveAttribute('data-dock')
      expect(container).toHaveClass('aspect-video')
    })
  })

  it('toque: pausar fica no centro e dois toques pulam 10 s no filme', async () => {
    await withScreen({ touch: true }, async () => {
      const movie = channel({ id: 'filme', url: 'http://example.test/filme.m3u8', catalog: { kind: 'movie' } })
      await startHls({ channel: movie })
      const video = getVideo()
      Object.defineProperty(video, 'duration', { configurable: true, value: 3600 })
      fireEvent(video, new Event('loadedmetadata'))
      video.getBoundingClientRect = () => ({ left: 0, width: 200 }) as DOMRect
      video.currentTime = 100
      // Um só botão de pausar: o do centro substitui o da barra de baixo.
      expect(screen.getAllByRole('button', { name: 'Pausar' })).toHaveLength(1)
      fireEvent.click(video, { clientX: 150 })
      fireEvent.click(video, { clientX: 150 })
      expect(video.currentTime).toBe(110)
      fireEvent.click(video, { clientX: 20 })
      expect(video.currentTime).toBe(110)
      fireEvent.click(video, { clientX: 20 })
      expect(video.currentTime).toBe(100)
      fireEvent.click(screen.getByRole('button', { name: 'Avançar 10 segundos' }))
      expect(video.currentTime).toBe(110)
      fireEvent.click(screen.getByRole('button', { name: 'Voltar 10 segundos' }))
      expect(video.currentTime).toBe(100)
    })
  })

  it('deslizar na vertical sobre o vídeo troca de canal no ao vivo', async () => {
    await withScreen({ touch: true }, async () => {
      const onZap = vi.fn()
      await startHls({ props: { onZap } })
      const video = getVideo()
      const swipe = (from: [number, number], to: [number, number], fingers = 1) => {
        fireEvent.touchStart(video, { touches: Array.from({ length: fingers }, () => ({ clientX: from[0], clientY: from[1] })) })
        fireEvent.touchEnd(video, { changedTouches: [{ clientX: to[0], clientY: to[1] }] })
      }
      swipe([100, 300], [105, 200])
      swipe([100, 200], [95, 300])
      expect(onZap.mock.calls.map(call => call[0])).toEqual([1, -1])
      swipe([100, 300], [100, 270])      // curto
      swipe([100, 300], [220, 200])      // inclinado
      swipe([100, 300], [100, 200], 2)   // dois dedos (zoom)
      fireEvent.touchEnd(video, { changedTouches: [{ clientX: 100, clientY: 0 }] })  // sem início
      expect(onZap).toHaveBeenCalledTimes(2)
    })
  })

  it('descarta a retomada antiga se trocar de filme durante o probe', async () => {
    removeElectron()
    const old = channel({ id: 'antigo', url: 'http://example.test/antigo.mkv', catalog: { kind: 'movie' } })
    const next = channel({ id: 'novo', url: 'http://example.test/novo.mkv', catalog: { kind: 'movie' } })
    let resolve!: (response: Response) => void
    const first = new Promise<Response>(done => { resolve = done })
    const metadata = vi.fn().mockReturnValueOnce(first).mockResolvedValue(Response.json({ duration: 120 }))
    vi.stubGlobal('fetch', metadata)
    try {
      const { switchChannel } = renderPlayer({
        channel: old,
        context: { vodProgressFor: vi.fn().mockReturnValueOnce({ channel: old, position: 64, duration: 120, updatedAt: 1 }) },
      })
      await waitFor(() => expect(metadata).toHaveBeenCalledTimes(1))
      switchChannel(next)
      await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
      expect(metadata.mock.calls[0][1].signal.aborted).toBe(true)
      await act(async () => resolve(Response.json({ duration: 120 })))
      expect(h.hlsInstances).toHaveLength(1)
      const url = h.hlsInstances[0].loadSource.mock.calls[0][0]
      expect(url).toContain('novo.mkv')
      expect(url).not.toContain('startMs')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('troca a faixa do MKV convertido no ponto em que o filme está', async () => {
    removeElectron()
    const movie = channel({ id: 'dual', url: 'http://example.test/dual.mkv', catalog: { kind: 'movie' } })
    const metadata = vi.fn().mockResolvedValue(Response.json({ duration: 3600, audio: [{ lang: 'por', name: 'Dublado' }, { lang: 'eng', name: '' }] }))
    vi.stubGlobal('fetch', metadata)
    try {
      await startHls({ channel: movie })
      expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(expect.not.stringContaining('audio='))
      getVideo().currentTime = 12
      fireEvent.click(screen.getByRole('button', { name: 'Faixa de áudio' }))
      fireEvent.click(screen.getByRole('menuitemradio', { name: 'Português · Dublado' }))
      expect(h.hlsInstances).toHaveLength(1)
      fireEvent.click(screen.getByRole('button', { name: 'Faixa de áudio' }))
      fireEvent.click(screen.getByRole('menuitemradio', { name: 'Inglês' }))
      await act(() => vi.dynamicImportSettled())
      await waitFor(() => expect(h.hlsInstances).toHaveLength(2))
      expect(h.hlsInstances[1].loadSource).toHaveBeenCalledWith(expect.stringMatching(/startMs=12000&audio=1$/))
      expect(metadata).toHaveBeenCalledTimes(1)
    } finally {
      localStorage.removeItem('iptv_audio_track')
      vi.unstubAllGlobals()
    }
  })

  it('no MP4 direto pergunta as faixas só quando o menu abre, e a troca passa à conversão', async () => {
    const movie = channel({ id: 'mp4', url: 'http://example.test/dual.mp4', catalog: { kind: 'movie' } })
    const metadata = vi.fn()
      .mockRejectedValueOnce(new Error('origem ocupada'))
      .mockResolvedValue(Response.json({ duration: 3600, audio: [{ lang: 'por' }, { lang: 'eng' }] }))
    vi.stubGlobal('fetch', metadata)
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue()
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: true, status: 200, contentType: 'video/mp4' }) })
    try {
      renderPlayer({ channel: movie })
      const video = getVideo()
      await waitFor(() => expect(video.getAttribute('src')).toContain('dual.mp4'))
      Object.defineProperty(video, 'videoWidth', { configurable: true, value: 320 })
      fireEvent(video, new Event('loadeddata'))
      await waitPlaying()
      expect(metadata).not.toHaveBeenCalled()
      const button = () => screen.getByRole('button', { name: 'Faixa de áudio' })
      fireEvent.click(button())
      expect(await screen.findByText('A fonte não informou as faixas de áudio.')).toBeInTheDocument()
      fireEvent.click(button())
      fireEvent.click(button())
      fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Inglês' }))
      await waitFor(() => expect(video.getAttribute('src')).toMatch(/hls-transcode.*audio=1/))
    } finally {
      localStorage.removeItem('iptv_audio_track')
      vi.unstubAllGlobals()
    }
  })

  it('retoma MKV na origem, volta fora da janela e salva o tempo absoluto', async () => {
    removeElectron()
    const saveVodProgress = vi.fn()
    const movie = channel({ id: 'filme', url: 'http://example.test/filme.mkv', catalog: { kind: 'movie' } })
    const metadata = vi.fn().mockResolvedValue(Response.json({ duration: 3600 }))
    vi.stubGlobal('fetch', metadata)
    try {
      await startHls({
        channel: movie,
        context: {
          vodProgressFor: vi.fn().mockReturnValue({ channel: movie, position: 600, duration: 3600, updatedAt: 1 }),
          saveVodProgress,
        },
      })
      expect(h.hlsInstances[0].loadSource).toHaveBeenCalledWith(expect.stringContaining('startMs=600000'))
      const video = getVideo()
      Object.defineProperty(video, 'duration', { configurable: true, value: 12 })
      video.currentTime = 3
      fireEvent.timeUpdate(video)
      expect(screen.getByRole('slider', { name: 'Posição do vídeo' })).toHaveAttribute('aria-valuenow', '603')
      fireEvent.pause(video)
      expect(saveVodProgress).toHaveBeenCalledWith(movie, 603, 3600)
      fireEvent.keyDown(window, { key: 'ArrowLeft' })
      await waitFor(() => expect(h.hlsInstances[1]?.loadSource).toHaveBeenCalledWith(expect.stringContaining('startMs=593000')))
      expect(h.hlsInstances[0].destroy).toHaveBeenCalled()
      expect(metadata).toHaveBeenCalledTimes(1)
      const params = new URL(metadata.mock.calls[0][0], location.href).searchParams
      expect(params.get('metadata')).toBe('1')
      expect(params.get('clientId')).toMatch(/^[A-Za-z0-9_-]{16,64}$/)
      for (const hls of h.hlsInstances) {
        expect(new URL(hls.loadSource.mock.calls[0][0], location.href).searchParams.get('clientId')).toBe(params.get('clientId'))
      }
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('retoma o VOD da posição salva e grava o progresso', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const saveVodProgress = vi.fn()
    const movie = channel({ id: 'filme', url: 'http://example.test/filme.m3u8', catalog: { kind: 'movie' } })
    await startHls({
      channel: movie,
      context: {
        vodProgressFor: vi.fn().mockReturnValue({ channel: movie, position: 600, duration: 3600, updatedAt: 1 }),
        saveVodProgress,
      },
    })
    const video = getVideo()
    Object.defineProperty(video, 'duration', { configurable: true, value: 3600 })
    fireEvent(video, new Event('loadedmetadata'))
    expect(video.currentTime).toBe(600)
    video.currentTime = 700
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
    expect(saveVodProgress).toHaveBeenCalledWith(movie, 700, 3600)
    fireEvent(video, new Event('pause'))
    expect(saveVodProgress).toHaveBeenCalledTimes(2)
  })

  it('pausar, esconder a página e fechá-la mandam o progresso na hora', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const saveVodProgress = vi.fn()
    const flushVodProgress = vi.fn()
    const movie = channel({ id: 'filme', url: 'http://example.test/filme.m3u8', catalog: { kind: 'movie' } })
    const view = await startHls({ channel: movie, context: { saveVodProgress, flushVodProgress } })
    const video = getVideo()
    Object.defineProperty(video, 'duration', { configurable: true, value: 3600 })
    fireEvent(video, new Event('playing'))
    video.currentTime = 700
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
    // O intervalo só guarda no aparelho.
    expect(saveVodProgress).toHaveBeenCalledTimes(1)
    expect(flushVodProgress).not.toHaveBeenCalled()
    fireEvent(video, new Event('pause'))
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
    fireEvent(document, new Event('visibilitychange'))
    visibility.mockReturnValue('visible')
    fireEvent(document, new Event('visibilitychange'))
    visibility.mockRestore()
    fireEvent(window, new Event('pagehide'))
    expect(flushVodProgress).toHaveBeenCalledTimes(3)
    view.unmount()
    expect(flushVodProgress).toHaveBeenCalledTimes(4)
    expect(saveVodProgress).toHaveBeenLastCalledWith(movie, 700, 3600)
  })

  it('título de addon retoma e grava pela chave do título, não pelo stream', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const saveVodProgress = vi.fn()
    const vodProgressFor = vi.fn().mockReturnValue({ channel: channel(), position: 900, duration: 3600, updatedAt: 1 })
    const stream = channel({ id: 'addon:tt9#1', progress_key: 'addon:movie:tt9', url: 'http://example.test/tt9.m3u8', catalog: { kind: 'movie' } })
    await startHls({ channel: stream, context: { vodProgressFor, saveVodProgress } })
    expect(vodProgressFor).toHaveBeenCalledWith('addon:movie:tt9')
    const video = getVideo()
    Object.defineProperty(video, 'duration', { configurable: true, value: 3600 })
    fireEvent(video, new Event('loadedmetadata'))
    expect(video.currentTime).toBe(900)
    fireEvent(video, new Event('pause'))
    expect(saveVodProgress).toHaveBeenCalledWith({ ...stream, id: 'addon:movie:tt9' }, 900, 3600)
  })

  it('não retoma perto do fim nem sem duração conhecida', async () => {
    const movie = channel({ id: 'quase', url: 'http://example.test/quase.m3u8', catalog: { kind: 'episode' } })
    const saveVodProgress = vi.fn()
    const view = await startHls({
      channel: movie,
      context: { vodProgressFor: vi.fn().mockReturnValue({ channel: movie, position: 3598, duration: 3600, updatedAt: 1 }), saveVodProgress },
    })
    const video = getVideo()
    fireEvent(video, new Event('loadedmetadata'))
    Object.defineProperty(video, 'duration', { configurable: true, value: 3600 })
    fireEvent(video, new Event('loadedmetadata'))
    expect(video.currentTime).toBe(0)
    view.unmount()
    expect(saveVodProgress).not.toHaveBeenCalled()
  })

  it('cabeçalho mostra programa atual, resolução real e título sem sufixo da fonte', async () => {
    vi.mocked(fetchGuide).mockResolvedValue({
      ok: true,
      ready: true,
      guide: {
        'globo-hd': {
          now: { title: 'Jornal Hoje', start: Date.now() / 1000 - 60, stop: Date.now() / 1000 + 600, description: 'Notícias do dia' },
          next: { title: 'Novela', start: Date.now() / 1000 + 600, stop: Date.now() / 1000 + 3600 },
        },
      },
    })
    await startHls({ channel: channel({ title: 'Globo HD 🇧🇷 (Op. 2)' }) })
    expect(await screen.findByText(/Agora: Jornal Hoje/)).toBeInTheDocument()
    expect(screen.getByText(/A seguir: Novela/)).toBeInTheDocument()
    expect(screen.getAllByText('Globo HD').length).toBeGreaterThan(0)
    expect(screen.getByText('Notícias do dia')).toBeInTheDocument()
    const video = getVideo()
    Object.defineProperty(video, 'videoHeight', { configurable: true, value: 720 })
    fireEvent(video, new Event('resize'))
    expect(screen.getByTitle('Resolução real do vídeo')).toHaveTextContent('720p')
  })

  it('numera fontes repetidas na gaveta', async () => {
    const variants = [
      { ...channel({ id: 'a', source: 'igual' }), label: 'HD · igual' },
      { ...channel({ id: 'b', source: 'igual' }), label: 'HD · igual' },
    ]
    renderPlayer({ channel: variants[0], variants })
    expect(screen.getByText('Fonte 1 · Igual')).toBeInTheDocument()
    expect(screen.getByText('Fonte 2 · Igual')).toBeInTheDocument()
  })
})


describe('VideoPlayer - COV-07: fallbacks e controles sem teste', () => {
  beforeEach(() => {
    // Outros testes restauram o spy de play() e apagam a implementação do setup.
    Object.defineProperty(window.HTMLMediaElement.prototype, 'play', {
      configurable: true,
      value: vi.fn().mockResolvedValue(undefined),
    })
  })

  async function renderPlaying(opts: Parameters<typeof renderPlayer>[0] = {}) {
    const utils = renderPlayer(opts)
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    h.hlsInstances[0].emit('hlsManifestParsed', null, { levels: [] })
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    return utils
  }

  it('transcode que estoura o prazo tenta mais uma vez antes do erro final', async () => {
    removeElectron()
    const support = vi.fn((type: string) => !type.includes('hvc1'))
    vi.stubGlobal('MediaSource', { isTypeSupported: support })
    try {
      renderPlayer({ channel: channel({ url: 'http://example.test/live.m3u8' }) })
      await waitFor(() => expect(h.hlsInstances).toHaveLength(1))
      h.hlsInstances[0].emit('hlsBufferCodecs', 'event', { video: { container: 'video/mp4', codec: 'hvc1.1.6.L120.90' } })
      await waitFor(() => expect(h.hlsInstances).toHaveLength(2))
      vi.useFakeTimers()
      // hls.js também recusa o HLS normalizado: sobra o player nativo, que no
      // cold start do transcode pode passar do prazo de 25 s.
      h.hlsInstances[1].emit('hlsError', 'event', { fatal: true })
      expect(getVideo().getAttribute('src')).toContain('/stream-transcode')
      act(() => { vi.advanceTimersByTime(25_000) })
      expect(screen.getAllByText(/aguardando a normalização/).length).toBeGreaterThan(0)
      expect(screen.queryByText('Fonte indisponível')).not.toBeInTheDocument()
      act(() => { vi.advanceTimersByTime(25_000) })
      expect(screen.getByText('Fonte indisponível')).toBeInTheDocument()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('autoplay recusado no MPEG-TS avisa para clicar no vídeo; AbortError não avisa', async () => {
    const play = vi.spyOn(window.HTMLMediaElement.prototype, 'play')
    play.mockRejectedValueOnce(new Error('NotAllowedError: play() failed'))
    try {
      const first = renderPlayer({ channel: channel({ url: 'http://example.test/canal.ts' }) })
      await waitFor(() => expect(h.mpegtsPlayers.length).toBe(1))
      await waitFor(() => expect(screen.getAllByText(/autoplay bloqueado, clique no vídeo para iniciar/).length).toBeGreaterThan(0))
      first.unmount()

      // Troca de fonte interrompe o play() anterior: isso não é bloqueio.
      play.mockRejectedValueOnce('AbortError: interrompido pelo próximo load')
      renderPlayer({ channel: channel({ id: 'b', url: 'http://example.test/outro.ts' }) })
      await waitFor(() => expect(h.mpegtsPlayers.length).toBe(2))
      await act(async () => {})
      expect(screen.queryAllByText(/autoplay bloqueado/)).toHaveLength(0)
    } finally {
      play.mockReset()
      play.mockResolvedValue(undefined)
    }
  })

  it('mudo e volume alterados fora do player (tecla do sistema) chegam ao estado', async () => {
    await renderPlaying()
    const video = getVideo()
    video.muted = true
    video.volume = 0.25
    fireEvent(video, new Event('volumechange'))
    // O slider espelha o volume novo e a preferência persiste no próximo canal.
    expect((screen.getByLabelText('Volume') as HTMLInputElement).value).toBe('0')
    video.muted = false
    fireEvent(video, new Event('volumechange'))
    expect((screen.getByLabelText('Volume') as HTMLInputElement).value).toBe('0.25')
  })

  it('Tab e Shift+Tab circulam entre o primeiro e o último controle', async () => {
    // jsdom não tem layout: getClientRects é sempre vazio e o player tomaria
    // tudo por invisível. Aqui "visível" é estar fora de painel escondido.
    const rects = vi.spyOn(window.HTMLElement.prototype, 'getClientRects').mockImplementation(function (this: HTMLElement) {
      return (this.closest('[aria-hidden="true"], [hidden]') ? [] : [{}]) as unknown as DOMRectList
    })
    try {
      await renderPlaying()
      const container = document.getElementById('player-container') as HTMLElement
      const focusables = Array.from(container.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'))
        .filter(el => el.tabIndex >= 0 && el.getClientRects().length > 0)
      const first = focusables[0]
      const last = focusables[focusables.length - 1]
      expect(focusables.length).toBeGreaterThan(2)

      // Foco fora do player: Tab entra pelo primeiro, Shift+Tab pelo último.
      ;(document.activeElement as HTMLElement | null)?.blur()
      fireEvent.keyDown(container, { key: 'Tab' })
      expect(document.activeElement).toBe(first)
      ;(document.activeElement as HTMLElement | null)?.blur()
      fireEvent.keyDown(container, { key: 'Tab', shiftKey: true })
      expect(document.activeElement).toBe(last)

      // Nas pontas, o foco dá a volta.
      fireEvent.keyDown(container, { key: 'Tab' })
      expect(document.activeElement).toBe(first)
      fireEvent.keyDown(container, { key: 'Tab', shiftKey: true })
      expect(document.activeElement).toBe(last)

      // Sem nada focável, o foco fica no próprio diálogo.
      rects.mockImplementation(() => [] as unknown as DOMRectList)
      fireEvent.keyDown(container, { key: 'Tab' })
      expect(document.activeElement).toBe(container)
    } finally {
      rects.mockRestore()
    }
  })

  it('fechar em tela cheia sai da tela cheia antes de fechar', async () => {
    const { onClose } = await renderPlaying()
    Object.defineProperty(document, 'fullscreenElement', {
      configurable: true,
      get: () => document.getElementById('player-container'),
    })
    fireEvent.click(screen.getByLabelText('Fechar player'))
    expect(document.exitFullscreen).toHaveBeenCalled()
    expect(onClose).toHaveBeenCalled()
  })

  it('clicar fora do painel lateral o fecha', async () => {
    await renderPlaying()
    fireEvent.click(screen.getByLabelText('Abrir/fechar painel do canal'))
    const aside = document.querySelector('aside')
    expect(aside?.getAttribute('aria-hidden')).toBe('false')
    // O fundo e o X do painel têm o mesmo rótulo; o fundo é o primeiro.
    fireEvent.click(screen.getAllByLabelText('Fechar painel')[0])
    expect(aside?.getAttribute('aria-hidden')).toBe('true')
  })
})

describe('VideoPlayer - relato da reprodução (AUD-19)', () => {
  it('relata uma vez que o canal abriu, com o tempo até o primeiro quadro', async () => {
    renderPlayer()
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    fireEvent(getVideo(), new Event('loadeddata'))
    expect(reportPlayback).toHaveBeenCalledExactlyOnceWith({
      kind: 'live',
      outcome: 'started',
      startupMs: expect.any(Number),
    })
  })

  it('filme que abre conta como VOD', async () => {
    renderPlayer({ channel: channel({ catalog: { kind: 'movie' } }) })
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    fireEvent(getVideo(), new Event('loadeddata'))
    await waitPlaying()
    expect(reportPlayback).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ kind: 'vod', outcome: 'started' }),
    )
  })

  it('falha do probe relata a classe com o status HTTP', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 404 }) })
    renderPlayer()
    await waitErrorPanel()
    expect(reportPlayback).toHaveBeenCalledExactlyOnceWith({
      kind: 'live',
      outcome: 'failed',
      error: 'probe_http_404',
    })
  })

  it('erro de rede do probe vira classe curta', async () => {
    installElectron({
      streamProbe: vi.fn().mockResolvedValue({ ok: false, errorCode: 'ECONNRESET', error: 'x' }),
    })
    renderPlayer()
    await waitErrorPanel()
    expect(reportPlayback).toHaveBeenCalledWith(expect.objectContaining({ error: 'probe_econnreset' }))
  })

  it('canal sem URL relata sem_url', async () => {
    renderPlayer({ channel: channel({ url: '   ' }) })
    await waitErrorPanel()
    expect(reportPlayback).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ error: 'sem_url' }))
  })

  it('troca automática para outra fonte não relata nada ainda', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 403 }) })
    const current = channel()
    const next = channel({ id: 'next', url: 'http://example.test/next.m3u8' })
    const { onPlay } = renderPlayer({ channel: current, variants: [current, next] })
    await waitFor(() => expect(onPlay).toHaveBeenCalled())
    expect(reportPlayback).not.toHaveBeenCalled()
  })

  it('"Testar novamente" é outra tentativa e relata de novo', async () => {
    installElectron({ streamProbe: vi.fn().mockResolvedValue({ ok: false, status: 500 }) })
    renderPlayer()
    await waitErrorPanel()
    fireEvent.click(screen.getByRole('button', { name: 'Testar novamente' }))
    await waitFor(() => expect(reportPlayback).toHaveBeenCalledTimes(2))
    expect(reportPlayback).toHaveBeenLastCalledWith(expect.objectContaining({ error: 'probe_http_500' }))
  })
})

describe('VideoPlayer - travadas e trocas de fonte (PIPE-08)', () => {
  const ended = () => vi.mocked(reportPlayback).mock.calls.map(([event]) => event).filter(event => event.outcome === 'ended')
  const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  /** Move o vídeo, como o navegador faz enquanto a imagem anda. */
  const advance = (video: HTMLVideoElement) => {
    Object.defineProperty(video, 'currentTime', { configurable: true, value: video.currentTime + 1, writable: true })
    fireEvent(video, new Event('timeupdate'))
  }

  /** Um passo por segundo: imagem parada por muito tempo aciona a reconexão. */
  const play = async (video: HTMLVideoElement, seconds: number) => {
    for (let i = 0; i < seconds; i++) { await tick(1000); advance(video) }
  }

  async function watching(opts: Parameters<typeof renderPlayer>[0] = {}) {
    const utils = renderPlayer(opts)
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const video = getVideo()
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    vi.useFakeTimers()
    fireEvent(video, new Event('loadeddata'))
    return { ...utils, video }
  }

  afterEach(() => vi.useRealTimers())

  it('ao fechar conta o tempo assistido e a travada, sem a pausa do usuário', async () => {
    const { video, unmount } = await watching()
    await play(video, 5)
    fireEvent(video, new Event('waiting'))
    await tick(400) // o aviso aparece aos 400 ms, e a conta começa com ele
    await tick(1500)
    advance(video)
    await play(video, 1)
    Object.defineProperty(video, 'paused', { configurable: true, value: true })
    fireEvent(video, new Event('pause'))
    await tick(60_000)
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    fireEvent(video, new Event('playing'))
    await tick(1000)
    expect(ended()).toEqual([])
    unmount()
    expect(ended()).toEqual([
      { kind: 'live', outcome: 'ended', watch: { watchedMs: 7400, stalledMs: 1500, stalls: 1, switches: 0 } },
    ])
  })

  it('espera de um salto na linha do tempo não é travada', async () => {
    const { video, unmount } = await watching({ channel: channel({ catalog: { kind: 'movie' } }) })
    await play(video, 3)
    Object.defineProperty(video, 'seeking', { configurable: true, value: true })
    fireEvent(video, new Event('waiting'))
    await tick(400)
    await tick(5000)
    unmount()
    expect(ended()).toEqual([
      { kind: 'vod', outcome: 'ended', watch: { watchedMs: 3400, stalledMs: 0, stalls: 0, switches: 0 } },
    ])
  })

  it('queda no ar é travada até a imagem voltar', async () => {
    const { video, unmount } = await watching()
    // O canal só conta como no ar depois de andar um pouco.
    await play(video, 11)
    h.hlsInstances[0].emit('hlsError', 'hlsError', { fatal: true })
    await act(() => vi.dynamicImportSettled())
    expect(h.hlsInstances).toHaveLength(2)
    await tick(3000)
    fireEvent(video, new Event('loadeddata'))
    fireEvent(video, new Event('playing'))
    await tick(2000)
    unmount()
    const [event] = ended()
    expect(event).toMatchObject({ watch: { stalls: 1, switches: 0 } })
    expect(event.outcome === 'ended' && event.watch.stalledMs).toBeGreaterThanOrEqual(3000)
  })

  it('troca automática durante a abertura conta na sessão; a escolhida à mão não', async () => {
    installElectron({
      streamProbe: vi.fn().mockResolvedValueOnce({ ok: false, status: 403 }).mockResolvedValue({ ok: true, status: 200 }),
    })
    const first = channel()
    const second = channel({ id: 'segunda', url: 'http://example.test/segunda.m3u8' })
    const { onPlay, switchChannel, unmount } = renderPlayer({ channel: first, variants: [first, second] })
    await waitFor(() => expect(onPlay).toHaveBeenCalled())
    switchChannel(second)
    await waitFor(() => expect(h.hlsInstances.length).toBe(1))
    const video = getVideo()
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    vi.useFakeTimers()
    fireEvent(video, new Event('loadeddata'))
    await play(video, 2)
    // Agora quem escolhe a fonte é o usuário: a espera é do gesto dele.
    switchChannel(first)
    await tick(0)
    await tick(4000)
    unmount()
    expect(ended()).toEqual([
      { kind: 'live', outcome: 'ended', watch: { watchedMs: 2000, stalledMs: 0, stalls: 0, switches: 1 } },
    ])
  })

  it('esconder a página encerra a sessão, e zapear não relata nada', async () => {
    const { switchChannel } = await watching()
    await tick(300)
    switchChannel(channel({ id: 'outro', url: 'http://example.test/outro.m3u8' }))
    expect(ended()).toEqual([])
    await act(() => vi.dynamicImportSettled())
    fireEvent(getVideo(), new Event('loadeddata'))
    fireEvent(getVideo(), new Event('playing'))
    await tick(4000)
    const uninstall = installPlaybackReportFlush()
    window.dispatchEvent(new Event('pagehide'))
    window.dispatchEvent(new Event('pagehide'))
    uninstall()
    expect(ended()).toHaveLength(1)
  })
})
