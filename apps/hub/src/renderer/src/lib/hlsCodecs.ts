import { canOpenDirect, rememberBlock } from './directMedia'

/**
 * O player HLS da Apple (iPhone, iPad) só mostra HEVC em fMP4 com a tag
 * `hvc1`. HEVC em MPEG-TS, ou anunciado como `hev1`, toca só o áudio e o
 * `<video>` não acusa erro. Estas funções leem o manifesto, e o começo do
 * primeiro segmento quando o manifesto não declara codec, antes de entregar o
 * canal ao player nativo.
 */

const HEVC = /^(?:hev1|hvc1|dvh1|dvhe)\b/i
const AVC = /^avc[13]\b/i

export interface MasterVideo {
  /** Há variante de vídeo em H.264: o player nativo escolhe essa. */
  avc: boolean
  /** Há variante HEVC. */
  hevc: boolean
  /** Toda variante HEVC usa a tag `hvc1` (ou Dolby Vision `dvh1`). */
  appleTag: boolean
  /** URI da primeira variante HEVC, como está no manifesto. */
  firstHevcUri: string
}

/** Codecs de vídeo de um manifesto mestre; `null` quando não é mestre ou não declara `CODECS`. */
export function readMasterVideo(manifest: string): MasterVideo | null {
  const lines = manifest.split(/\r?\n/)
  const found: MasterVideo = { avc: false, hevc: false, appleTag: true, firstHevcUri: '' }
  let declared = false
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim()
    if (!line.startsWith('#EXT-X-STREAM-INF:')) continue
    const codecs = /CODECS="([^"]*)"/i.exec(line)?.[1]
    if (!codecs) continue
    for (const codec of codecs.split(',').map(c => c.trim())) {
      if (AVC.test(codec)) {
        found.avc = true
        declared = true
      } else if (HEVC.test(codec)) {
        declared = true
        if (!found.hevc) {
          found.firstHevcUri = lines.slice(i + 1).map(l => l.trim()).find(l => l && !l.startsWith('#')) ?? ''
        }
        found.hevc = true
        if (!/^(?:hvc1|dvh1)\b/i.test(codec)) found.appleTag = false
      }
    }
  }
  return declared ? found : null
}

async function fetchText(url: string, signal: AbortSignal): Promise<string> {
  const res = await fetch(url, { credentials: 'same-origin', referrerPolicy: 'no-referrer', signal })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return await res.text()
}

/** Primeiros `limit` bytes de um recurso; a leitura para ali, sem baixar o resto. */
async function fetchHead(url: string, signal: AbortSignal, limit: number): Promise<Uint8Array> {
  const res = await fetch(url, { credentials: 'same-origin', referrerPolicy: 'no-referrer', signal })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  const reader = res.body?.getReader()
  if (!reader) return new Uint8Array(await res.arrayBuffer()).subarray(0, limit)
  const head = new Uint8Array(limit)
  let size = 0
  while (size < limit) {
    const { done, value } = await reader.read()
    if (done || !value) break
    const part = value.subarray(0, limit - size)
    head.set(part, size)
    size += part.length
  }
  void reader.cancel().catch(() => undefined)
  return head.subarray(0, size)
}

const TS_PACKET = 188
const TS_SYNC = 0x47
/** H.264: o único vídeo que o HLS da Apple decodifica em MPEG-TS. */
const TS_AVC = 0x1b
/** MPEG-1, MPEG-2, MPEG-4 parte 2, HEVC e VC-1: em MPEG-TS, a Apple toca só o áudio. */
const TS_VIDEO_APPLE_REFUSES = new Set([0x01, 0x02, 0x10, 0x24, 0xea])

/**
 * Tipos de fluxo (`stream_type`) da primeira PMT de um trecho MPEG-TS; `null`
 * quando o trecho não é MPEG-TS legível (cifrado, cortado antes da PMT).
 */
export function readTsStreamTypes(bytes: Uint8Array): number[] | null {
  let first = 0
  while (first + TS_PACKET < bytes.length && !(bytes[first] === TS_SYNC && bytes[first + TS_PACKET] === TS_SYNC)) {
    first += 1
  }
  let pmtPid = -1
  for (let at = first; at + TS_PACKET <= bytes.length && bytes[at] === TS_SYNC; at += TS_PACKET) {
    const pid = ((bytes[at + 1] & 0x1f) << 8) | bytes[at + 2]
    const starts = (bytes[at + 1] & 0x40) !== 0
    const adaptation = (bytes[at + 3] >> 4) & 0x3
    if (!starts || !(adaptation & 0x1) || (pid !== 0 && pid !== pmtPid)) continue
    let p = at + 4 + (adaptation & 0x2 ? 1 + bytes[at + 4] : 0)
    p += 1 + bytes[p]
    const end = Math.min(p + 3 + (((bytes[p + 1] & 0x0f) << 8) | bytes[p + 2]) - 4, at + TS_PACKET)
    if (pid === 0) {
      for (let i = p + 8; i + 4 <= end; i += 4) {
        if ((bytes[i] << 8) | bytes[i + 1]) {
          pmtPid = ((bytes[i + 2] & 0x1f) << 8) | bytes[i + 3]
          break
        }
      }
    } else if (bytes[p] === 0x02) {
      const types: number[] = []
      let i = p + 12 + (((bytes[p + 10] & 0x0f) << 8) | bytes[p + 11])
      while (i + 5 <= end) {
        types.push(bytes[i])
        i += 5 + (((bytes[i + 3] & 0x0f) << 8) | bytes[i + 4])
      }
      return types
    }
  }
  return null
}

/** Vídeo (H.264, HEVC) e áudio (MPEG, AAC em ADTS) que o hls.js lê de MPEG-TS. */
const TS_VIDEO_HLSJS = new Set([TS_AVC, 0x24])
const TS_AUDIO_HLSJS = new Set([0x03, 0x04, 0x0f])
const TS_AC3 = 0x81
/** LATM, AC-3, DTS e E-AC-3: áudio que o hls.js descarta, o AC-3 só sem decoder. */
const TS_AUDIO_HLSJS_IGNORES = new Set([0x11, TS_AC3, 0x82, 0x85, 0x86, 0x87, 0x8a])

/**
 * `true` quando o hls.js tocaria este segmento sem imagem ou sem som. Ele pula
 * sem erro a faixa de um tipo que não conhece: canal em MPEG-2 toca só o áudio,
 * e canal com áudio LATM fica mudo. Basta uma faixa legível de cada lado, porque
 * canal com áudio AAC e AC-3 toca o AAC.
 */
export function hlsJsDropsTrack(segment: Uint8Array): boolean {
  const types = readTsStreamTypes(segment.subarray(0, 64 * 1024))
  if (!types) return false
  const ac3 = window.MediaSource?.isTypeSupported?.('audio/mp4; codecs="ac-3"') ?? false
  const lost = (ignored: Set<number>, played: (type: number) => boolean) =>
    types.some(type => ignored.has(type)) && !types.some(played)
  return lost(TS_VIDEO_APPLE_REFUSES, type => TS_VIDEO_HLSJS.has(type))
    || lost(TS_AUDIO_HLSJS_IGNORES, type => TS_AUDIO_HLSJS.has(type) || (ac3 && type === TS_AC3))
}

const firstUri = (lines: string[], from = 0): string =>
  lines.slice(from).map(l => l.trim()).find(l => l && !l.startsWith('#')) ?? ''

const includesAscii = (bytes: Uint8Array, text: string): boolean => {
  const codes = [...text].map(c => c.charCodeAt(0))
  for (let i = 0; i + codes.length <= bytes.length; i++) {
    if (codes.every((code, k) => bytes[i + k] === code)) return true
  }
  return false
}

/** Playlist de mídia: o codec está no segmento (MPEG-TS) ou no `EXT-X-MAP` (fMP4). */
async function mediaShowsVideo(manifest: string, base: string, signal: AbortSignal): Promise<boolean> {
  const lines = manifest.split(/\r?\n/)
  const resolve = (uri: string) => new URL(uri, new URL(base, window.location.href)).href
  const map = /#EXT-X-MAP:.*?URI="([^"]+)"/.exec(manifest)?.[1]
  if (map) {
    const init = await fetchHead(resolve(map), signal, 16 * 1024)
    return !includesAscii(init, 'hev1') && !includesAscii(init, 'dvhe')
  }
  const segment = firstUri(lines, lines.findIndex(l => l.startsWith('#EXTINF')))
  if (!segment) return true
  // A PMT se repete a cada fração de segundo; 64 KiB bastam com folga.
  const types = readTsStreamTypes(await fetchHead(resolve(segment), signal, 64 * 1024))
  if (!types || types.includes(TS_AVC)) return true
  return !types.some(type => TS_VIDEO_APPLE_REFUSES.has(type))
}

/**
 * `false` quando o HLS nativo da Apple tocaria este manifesto sem imagem:
 * HEVC anunciado como `hev1`, HEVC fora de fMP4, ou vídeo em MPEG-TS que não
 * é H.264. Sem `CODECS` no manifesto (playlist de mídia direta, comum em
 * listas IPTV), o codec é lido no começo do primeiro segmento.
 * Na dúvida (rede, prazo, segmento cifrado) responde `true`: o caminho
 * nativo segue valendo e o vigia de quadros do player cobre o resto.
 */
export async function appleNativeShowsVideo(src: string, timeoutMs = 4000, proxy?: string): Promise<boolean> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const { signal } = controller
  const inspect = async (src: string) => {
    const manifest = await fetchText(src, signal)
    if (!manifest.includes('#EXT-X-STREAM-INF:')) return await mediaShowsVideo(manifest, src, signal)
    const master = readMasterVideo(manifest)
    if (master?.avc) return true
    if (master?.hevc && !master.appleTag) return false
    const lines = manifest.split(/\r?\n/)
    const uri = master?.firstHevcUri || firstUri(lines, lines.findIndex(l => l.trim().startsWith('#EXT-X-STREAM-INF:')) + 1)
    if (!uri) return !master?.hevc
    const variant = new URL(uri, new URL(src, window.location.href)).href
    const media = await fetchText(variant, signal)
    if (master?.hevc && !media.includes('#EXT-X-MAP:')) return false
    return await mediaShowsVideo(media, variant, signal)
  }
  try {
    // O fetch da sonda exige CORS, o player da Apple não. Preserva o
    // orçamento único de quatro segundos e a decisão do player nativo.
    if (!proxy) return await inspect(src)
    if (!canOpenDirect(src, 'probe')) return await inspect(proxy)
    try { return await inspect(src) }
    catch {
      if (navigator.onLine !== false) rememberBlock(src, 'probe')
      if (signal.aborted) return true
      return await inspect(proxy)
    }
  } catch {
    return true
  } finally {
    clearTimeout(timer)
  }
}

const RECORDED_MIN_SECONDS = 600

/**
 * O que a lista HLS da origem diz de si: `live` sem fim marcado, `recorded`
 * com fim e 10 min ou mais, `ended` com fim e menos que isso (transmissão
 * encerrada ou canal em laço). `null` quando não deu para ler. O FFmpeg esconde
 * essa informação: a saída dele parece ao vivo nos três casos.
 */
export async function sourcePlaylistState(src: string, timeoutMs = 4000): Promise<'live' | 'ended' | 'recorded' | null> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    let text = await fetchText(src, controller.signal)
    if (text.includes('#EXT-X-STREAM-INF:')) {
      const lines = text.split(/\r?\n/)
      const uri = firstUri(lines, lines.findIndex(l => l.trim().startsWith('#EXT-X-STREAM-INF:')) + 1)
      if (!uri) return null
      text = await fetchText(new URL(uri, new URL(src, window.location.href)).href, controller.signal)
    }
    if (!text.includes('#EXTINF:')) return null
    if (!text.includes('#EXT-X-ENDLIST')) return 'live'
    const seconds = [...text.matchAll(/#EXTINF:([\d.]+)/g)].reduce((sum, m) => sum + Number(m[1]), 0)
    return seconds >= RECORDED_MIN_SECONDS ? 'recorded' : 'ended'
  } catch {
    return null
  } finally {
    clearTimeout(timer)
  }
}

/** Marca, por aparelho, que o contador de quadros do `<video>` nativo funciona. */
export const FRAME_COUNTER_KEY = 'iptv_native_frame_counter'

type FrameSource = Pick<HTMLVideoElement, 'currentTime' | 'videoHeight'> & {
  getVideoPlaybackQuality?: () => { totalVideoFrames: number }
  webkitDecodedFrameCount?: number
}

/** Quadros de vídeo já decodificados pelo elemento. */
export function decodedFrames(video: FrameSource): number {
  return video.getVideoPlaybackQuality?.().totalVideoFrames || video.webkitDecodedFrameCount || 0
}

function counterTrusted(): boolean {
  try {
    return localStorage.getItem(FRAME_COUNTER_KEY) === '1'
  } catch {
    return false
  }
}

/**
 * Vigia o player nativo logo depois de ele dizer que está tocando: se o tempo
 * avança, há faixa de vídeo e nenhum quadro foi decodificado, o canal está só
 * com áudio (codec de vídeo que o aparelho não decodifica) e `onNoPicture`
 * troca de caminho.
 *
 * O contador só vale depois de ter passado de zero neste aparelho: num
 * navegador em que ele não funciona, todo canal pareceria sem imagem. Rádio
 * (sem faixa de vídeo, `videoHeight` 0) nunca dispara.
 */
export function watchNativePicture(
  video: FrameSource,
  onNoPicture: () => void,
  { intervalMs = 1000, graceSeconds = 4, maxTicks = 20 } = {},
): () => void {
  const start = video.currentTime
  let ticks = 0
  const stop = () => clearInterval(timer)
  const timer = setInterval(() => {
    ticks += 1
    if (decodedFrames(video) > 0) {
      try {
        localStorage.setItem(FRAME_COUNTER_KEY, '1')
      } catch {
        // Armazenamento bloqueado: o vigia segue desligado neste aparelho.
      }
      stop()
    } else if (counterTrusted() && video.videoHeight > 0 && video.currentTime - start >= graceSeconds) {
      stop()
      onNoPicture()
    } else if (ticks >= maxTicks) {
      stop()
    }
  }, intervalMs)
  return stop
}
