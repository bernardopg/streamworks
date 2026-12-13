import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  FRAME_COUNTER_KEY,
  appleNativeShowsVideo,
  decodedFrames,
  readMasterVideo,
  watchNativePicture,
} from './hlsCodecs'

const master = (...variants: Array<[codecs: string, uri: string]>) => [
  '#EXTM3U',
  ...variants.flatMap(([codecs, uri]) => [
    `#EXT-X-STREAM-INF:BANDWIDTH=2000000,CODECS="${codecs}",RESOLUTION=1280x720`,
    uri,
  ]),
].join('\n')

const MEDIA_TS = '#EXTM3U\n#EXTINF:6,\nseg1.ts\n'
const MEDIA_FMP4 = '#EXTM3U\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:6,\nseg1.m4s\n'

function serve(bodies: Record<string, string>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    const key = Object.keys(bodies).find(k => url.endsWith(k))
    return key ? new Response(bodies[key]) : new Response('', { status: 404 })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

describe('readMasterVideo', () => {
  it('reconhece HEVC e a tag de cada variante', () => {
    expect(readMasterVideo(master(['hev1.1.6.L93.B0,mp4a.40.2', 'a.m3u8']))).toEqual({
      avc: false, hevc: true, appleTag: false, firstHevcUri: 'a.m3u8',
    })
    expect(readMasterVideo(master(['mp4a.40.2,hvc1.2.4.L120.B0', 'b.m3u8'], ['dvh1.05.06,ec-3', 'c.m3u8']))).toEqual({
      avc: false, hevc: true, appleTag: true, firstHevcUri: 'b.m3u8',
    })
    expect(readMasterVideo(master(['avc1.640028,mp4a.40.2', 'a.m3u8'], ['hev1.1.6.L93.B0', 'b.m3u8']))).toMatchObject({
      avc: true, hevc: true,
    })
  })

  it('não opina sobre playlist de mídia nem mestre sem CODECS', () => {
    expect(readMasterVideo(MEDIA_TS)).toBeNull()
    expect(readMasterVideo('#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\na.m3u8\n')).toBeNull()
    expect(readMasterVideo(master(['mp4a.40.2', 'radio.m3u8']))).toBeNull()
  })
})

describe('appleNativeShowsVideo', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('HEVC anunciado como hev1 fica sem imagem no player da Apple', async () => {
    const fetchMock = serve({ '/master.m3u8': master(['hev1.1.6.L93.B0,mp4a.40.2', 'v.m3u8']) })
    expect(await appleNativeShowsVideo('/master.m3u8')).toBe(false)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('hvc1 só passa quando a variante é fMP4', async () => {
    serve({ '/a/master.m3u8': master(['hvc1.1.6.L93.B0,mp4a.40.2', 'v.m3u8']), '/a/v.m3u8': MEDIA_FMP4 })
    expect(await appleNativeShowsVideo('/a/master.m3u8')).toBe(true)
    serve({ '/a/master.m3u8': master(['hvc1.1.6.L93.B0,mp4a.40.2', 'v.m3u8']), '/a/v.m3u8': MEDIA_TS })
    expect(await appleNativeShowsVideo('/a/master.m3u8')).toBe(false)
  })

  it('H.264, variantes mistas, playlist de mídia e falha de rede seguem no nativo', async () => {
    serve({
      '/avc.m3u8': master(['avc1.640028,mp4a.40.2', 'v.m3u8']),
      '/misto.m3u8': master(['avc1.640028', 'a.m3u8'], ['hev1.1.6.L93.B0', 'b.m3u8']),
      '/media.m3u8': MEDIA_TS,
    })
    expect(await appleNativeShowsVideo('/avc.m3u8')).toBe(true)
    expect(await appleNativeShowsVideo('/misto.m3u8')).toBe(true)
    expect(await appleNativeShowsVideo('/media.m3u8')).toBe(true)
    expect(await appleNativeShowsVideo('/fora.m3u8')).toBe(true)
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('rede')))
    expect(await appleNativeShowsVideo('/avc.m3u8')).toBe(true)
  })
})

describe('watchNativePicture', () => {
  const video = { currentTime: 0, videoHeight: 720, frames: 0, getVideoPlaybackQuality() { return { totalVideoFrames: this.frames } } }

  beforeEach(() => {
    vi.useFakeTimers()
    localStorage.clear()
    Object.assign(video, { currentTime: 0, videoHeight: 720, frames: 0 })
  })
  afterEach(() => vi.useRealTimers())

  const advance = (seconds: number) => {
    for (let i = 0; i < seconds; i++) {
      video.currentTime += 1
      vi.advanceTimersByTime(1000)
    }
  }

  it('lê o contador padrão e o do WebKit', () => {
    expect(decodedFrames({ currentTime: 0, videoHeight: 0 })).toBe(0)
    expect(decodedFrames({ currentTime: 0, videoHeight: 0, webkitDecodedFrameCount: 7 })).toBe(7)
    expect(decodedFrames({ ...video, frames: 3 })).toBe(3)
  })

  it('sem contador comprovado neste aparelho nunca troca de caminho', () => {
    const onNoPicture = vi.fn()
    watchNativePicture(video, onNoPicture)
    advance(30)
    expect(onNoPicture).not.toHaveBeenCalled()
  })

  it('quadro decodificado comprova o contador e encerra o vigia', () => {
    const onNoPicture = vi.fn()
    watchNativePicture(video, onNoPicture)
    video.frames = 30
    advance(1)
    expect(localStorage.getItem(FRAME_COUNTER_KEY)).toBe('1')
    video.frames = 0
    advance(30)
    expect(onNoPicture).not.toHaveBeenCalled()
  })

  it('com contador comprovado, tempo avançando sem quadro troca de caminho uma vez', () => {
    localStorage.setItem(FRAME_COUNTER_KEY, '1')
    const onNoPicture = vi.fn()
    watchNativePicture(video, onNoPicture)
    advance(3)
    expect(onNoPicture).not.toHaveBeenCalled()
    advance(10)
    expect(onNoPicture).toHaveBeenCalledTimes(1)
  })

  it('rádio, vídeo parado e vigia cancelado não disparam', () => {
    localStorage.setItem(FRAME_COUNTER_KEY, '1')
    const onNoPicture = vi.fn()
    video.videoHeight = 0
    watchNativePicture(video, onNoPicture)
    advance(30)
    video.videoHeight = 720
    watchNativePicture(video, onNoPicture)
    vi.advanceTimersByTime(30_000)
    const stop = watchNativePicture(video, onNoPicture)
    stop()
    advance(30)
    expect(onNoPicture).not.toHaveBeenCalled()
  })
})
