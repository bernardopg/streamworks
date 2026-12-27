import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  FRAME_COUNTER_KEY,
  appleNativeShowsVideo,
  decodedFrames,
  hlsJsDropsTrack,
  readMasterVideo,
  readTsStreamTypes,
  sourcePlaylistState,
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

/** Pacote MPEG-TS de 188 bytes com uma seção PSI no PID dado. */
function tsPacket(pid: number, section: number[], adaptation = 0): number[] {
  const header = [0x47, 0x40 | (pid >> 8), pid & 0xff, adaptation ? 0x30 : 0x10]
  const stuffing = adaptation ? [adaptation, ...Array<number>(adaptation).fill(0xff)] : []
  const packet = [...header, ...stuffing, 0x00, ...section]
  return [...packet, ...Array<number>(188 - packet.length).fill(0xff)]
}

/** Trecho MPEG-TS sintético: lixo inicial, PAT, PMT com os `stream_type` dados. */
function tsWith(types: number[], { junk = 0, adaptation = 0 } = {}): Uint8Array {
  const pat = [0x00, 0xb0, 17, 0, 1, 0xc1, 0, 0, 0, 0, 0xe0, 0x1f, 0, 1, 0xf0, 0x00, 0, 0, 0, 0]
  const streams = types.flatMap((type, n) => [type, 0xe1, n, 0xf0, 2, 0x0a, 0x00])
  const pmt = [0x02, 0xb0, 13 + streams.length, 0, 1, 0xc1, 0, 0, 0xe1, 0, 0xf0, 0, ...streams, 0, 0, 0, 0]
  const other = tsPacket(0x100, [0xff])
  return new Uint8Array([
    ...Array<number>(junk).fill(0x00), ...tsPacket(0, pat), ...other, ...tsPacket(0x1000, pmt, adaptation), ...other,
  ])
}

function serve(bodies: Record<string, string | Uint8Array>) {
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

describe('readTsStreamTypes', () => {
  it('lê os tipos de fluxo da PMT, com lixo antes e campo de adaptação', () => {
    expect(readTsStreamTypes(tsWith([0x24, 0x0f]))).toEqual([0x24, 0x0f])
    expect(readTsStreamTypes(tsWith([0x1b, 0x03], { junk: 7, adaptation: 5 }))).toEqual([0x1b, 0x03])
  })

  it('não opina sobre bytes que não são MPEG-TS nem sobre trecho sem PMT', () => {
    expect(readTsStreamTypes(new Uint8Array(4096).fill(0x5a))).toBeNull()
    expect(readTsStreamTypes(tsWith([0x24]).subarray(0, 188 * 2))).toBeNull()
    expect(readTsStreamTypes(new Uint8Array(0))).toBeNull()
  })
})

describe('hlsJsDropsTrack', () => {
  afterEach(() => vi.unstubAllGlobals())

  it.each([
    ['H.264 e AAC', [0x1b, 0x0f], false],
    ['HEVC e MP3', [0x24, 0x03], false],
    ['rádio em AAC', [0x0f], false],
    ['MPEG-2 e AAC', [0x02, 0x0f], true],
    ['VC-1 e AAC', [0xea, 0x0f], true],
    ['H.264 e LATM', [0x1b, 0x11], true],
    ['H.264 e AC-3 sem decoder', [0x1b, 0x81], true],
    ['H.264, AC-3 e AAC', [0x1b, 0x81, 0x0f], false],
    ['H.264 e legenda privada', [0x1b, 0x06], false],
  ])('%s', (_name, types, dropped) => {
    expect(hlsJsDropsTrack(tsWith(types))).toBe(dropped)
  })

  it('mantém o AC-3 que o navegador decodifica e o segmento que não é MPEG-TS', () => {
    vi.stubGlobal('MediaSource', { isTypeSupported: (type: string) => type.includes('ac-3') })
    expect(hlsJsDropsTrack(tsWith([0x1b, 0x81]))).toBe(false)
    expect(hlsJsDropsTrack(tsWith([0x1b, 0x82]))).toBe(true)
    expect(hlsJsDropsTrack(new Uint8Array(4096))).toBe(false)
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

  it('playlist de mídia direta: o codec vem do primeiro segmento MPEG-TS', async () => {
    const fetchMock = serve({
      '/hevc/index.m3u8': MEDIA_TS, '/hevc/seg1.ts': tsWith([0x24, 0x0f]),
      '/mpeg2/index.m3u8': MEDIA_TS, '/mpeg2/seg1.ts': tsWith([0x02, 0x03]),
      '/avc/index.m3u8': MEDIA_TS, '/avc/seg1.ts': tsWith([0x1b, 0x0f]),
      '/radio/index.m3u8': MEDIA_TS, '/radio/seg1.ts': tsWith([0x0f]),
      '/cifrado/index.m3u8': MEDIA_TS, '/cifrado/seg1.ts': new Uint8Array(2048).fill(0x5a),
      '/vazio/index.m3u8': '#EXTM3U\n#EXT-X-ENDLIST\n',
    })
    expect(await appleNativeShowsVideo('/hevc/index.m3u8')).toBe(false)
    expect(await appleNativeShowsVideo('/mpeg2/index.m3u8')).toBe(false)
    expect(await appleNativeShowsVideo('/avc/index.m3u8')).toBe(true)
    expect(await appleNativeShowsVideo('/radio/index.m3u8')).toBe(true)
    expect(await appleNativeShowsVideo('/cifrado/index.m3u8')).toBe(true)
    expect(await appleNativeShowsVideo('/vazio/index.m3u8')).toBe(true)
    expect(fetchMock.mock.calls.map(([url]) => String(url))).toContain('http://localhost:3000/hevc/seg1.ts')
  })

  it('lê só o começo do segmento e larga o resto', async () => {
    const cancel = vi.fn(async () => undefined)
    const chunks = [tsWith([0x24]), new Uint8Array(70 * 1024), new Uint8Array(1024)]
    const read = vi.fn(async () => (chunks.length ? { done: false, value: chunks.shift() } : { done: true, value: undefined }))
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => (String(input).endsWith('.m3u8')
      ? new Response(MEDIA_TS)
      : { ok: true, body: { getReader: () => ({ read, cancel }) } })))
    expect(await appleNativeShowsVideo('/a/index.m3u8')).toBe(false)
    expect(read).toHaveBeenCalledTimes(2)
    expect(cancel).toHaveBeenCalledTimes(1)
  })

  it('segmento sem corpo legível por partes cai no arrayBuffer', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => (String(input).endsWith('.m3u8')
      ? new Response(MEDIA_TS)
      : { ok: true, body: null, arrayBuffer: async () => tsWith([0x24]).buffer })))
    expect(await appleNativeShowsVideo('/a/index.m3u8')).toBe(false)
  })

  it('mestre sem CODECS segue a primeira variante até o segmento', async () => {
    const semCodecs = '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=2000000\nv/index.m3u8\n'
    serve({ '/m.m3u8': semCodecs, '/v/index.m3u8': MEDIA_TS, '/v/seg1.ts': tsWith([0x24, 0x0f]) })
    expect(await appleNativeShowsVideo('/m.m3u8')).toBe(false)
    serve({ '/m.m3u8': semCodecs, '/v/index.m3u8': MEDIA_TS, '/v/seg1.ts': tsWith([0x1b, 0x0f]) })
    expect(await appleNativeShowsVideo('/m.m3u8')).toBe(true)
    serve({ '/m.m3u8': '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n' })
    expect(await appleNativeShowsVideo('/m.m3u8')).toBe(true)
  })

  it('fMP4 com HEVC marcado como hev1 no init fica sem imagem', async () => {
    const init = (tag: string) => new Uint8Array([0, 0, 0, 24, ...[...`ftypiso5....moov${tag}`].map(c => c.charCodeAt(0))])
    serve({ '/a/index.m3u8': MEDIA_FMP4, '/a/init.mp4': init('hev1') })
    expect(await appleNativeShowsVideo('/a/index.m3u8')).toBe(false)
    serve({ '/a/index.m3u8': MEDIA_FMP4, '/a/init.mp4': init('hvc1') })
    expect(await appleNativeShowsVideo('/a/index.m3u8')).toBe(true)
  })

  it('estouro do prazo deixa o canal no player nativo', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('fetch', vi.fn((_input: RequestInfo | URL, init?: RequestInit) => new Promise((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new Error('abortado')))
    })))
    const result = appleNativeShowsVideo('/lento.m3u8', 1000)
    await vi.advanceTimersByTimeAsync(1000)
    expect(await result).toBe(true)
    vi.useRealTimers()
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

describe('sourcePlaylistState', () => {
  afterEach(() => vi.unstubAllGlobals())
  const list = (segments: number, end = '') => `#EXTM3U\n${'#EXTINF:10,\nseg.ts\n'.repeat(segments)}${end}`
  const serve = (files: Record<string, string>) => vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const body = files[String(input).split('/').at(-1)!]
    return body === undefined ? new Response('', { status: 503 }) : new Response(body)
  }))

  it('distingue ao vivo, encerrada e gravada, também pelo manifesto mestre', async () => {
    serve({
      'live.m3u8': list(5), 'end.m3u8': list(5, '#EXT-X-ENDLIST'), 'vod.m3u8': list(60, '#EXT-X-ENDLIST'),
      'master.m3u8': '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nvod.m3u8\n',
    })
    const states = await Promise.all(['live', 'end', 'vod', 'master'].map(n => sourcePlaylistState(`http://o.test/${n}.m3u8`)))
    expect(states).toEqual(['live', 'ended', 'recorded', 'recorded'])
  })

  it('sem lista legível não afirma nada', async () => {
    serve({ 'pagina.m3u8': '<html>', 'vazio.m3u8': '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n' })
    for (const name of ['pagina', 'vazio', 'ausente']) {
      expect(await sourcePlaylistState(`http://o.test/${name}.m3u8`)).toBeNull()
    }
  })
})
