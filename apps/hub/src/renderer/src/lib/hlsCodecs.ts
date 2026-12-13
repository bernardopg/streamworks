/**
 * O player HLS da Apple (iPhone, iPad) só mostra HEVC em fMP4 com a tag
 * `hvc1`. HEVC em MPEG-TS, ou anunciado como `hev1`, toca só o áudio e o
 * `<video>` não acusa erro. Estas funções leem o manifesto antes de entregar
 * o canal ao player nativo.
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

async function fetchText(url: string, timeoutMs: number): Promise<string> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const res = await fetch(url, { credentials: 'include', signal: controller.signal })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return await res.text()
  } finally {
    clearTimeout(timer)
  }
}

/**
 * `false` quando o HLS nativo da Apple tocaria este manifesto sem imagem.
 * Na dúvida (manifesto sem `CODECS`, rede, prazo) responde `true`: o caminho
 * nativo segue valendo e o vigia de quadros do player cobre o resto.
 */
export async function appleNativeShowsVideo(src: string, timeoutMs = 2500): Promise<boolean> {
  try {
    const master = readMasterVideo(await fetchText(src, timeoutMs))
    if (!master || master.avc || !master.hevc) return true
    if (!master.appleTag || !master.firstHevcUri) return false
    const variant = new URL(master.firstHevcUri, new URL(src, window.location.href)).href
    return (await fetchText(variant, timeoutMs)).includes('#EXT-X-MAP:')
  } catch {
    return true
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
