import { apiProbe, isServerStream } from '@/api/client'
import type { Channel, StreamProbeResult } from '@/types'

// O probe valida a origem e descobre o Content-Type real antes do player, mas
// custava ~3 s em cada abertura. Resultados bons ficam em cache por alguns
// minutos (zapping e "voltar ao canal" reabrem o mesmo stream) e o card pode
// antecipá-lo ao receber hover/foco. Falhas nunca entram no cache: a próxima
// tentativa precisa testar a origem de novo.
export const PROBE_CACHE_TTL_MS = 3 * 60 * 1000
const PROBE_CACHE_LIMIT = 64
// HUB-03: prazo do lado do renderer. O main tem 8 s para a sonda e 3 s para
// negociar o HLS da origem, mas uma origem que manda os headers e para
// segurava a IPC sem resposta e o player ficava em "Validando origem" (e, pelo
// cache, a próxima abertura também). Passado o prazo, vale como falha: o
// player tenta a próxima fonte ou mostra o erro.
export const PROBE_RENDERER_TIMEOUT_MS = 15_000

interface CacheEntry {
  at: number
  result: Promise<StreamProbeResult>
}

const cache = new Map<string, CacheEntry>()

function cacheKey(url: string, headers?: Record<string, string>): string {
  const pairs = Object.entries(headers ?? {}).sort(([a], [b]) => a.localeCompare(b))
  return `${url}\u0000${JSON.stringify(pairs)}`
}

function runProbe(url: string, headers?: Record<string, string>): Promise<StreamProbeResult> {
  // Promise.resolve + then: exceção síncrona da bridge também vira falha do
  // probe, em vez de escapar do timer de prefetch do card.
  const probe = Promise.resolve().then(() => (window.electron?.streamProbe
    ? window.electron.streamProbe(url, ...(headers ? [headers] : []))
    : apiProbe(url))).catch((err): StreamProbeResult => ({
    ok: false,
    error: err instanceof Error ? err.message : String(err),
  }))
  let timer: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<StreamProbeResult>(resolve => {
    timer = setTimeout(() => resolve({
      ok: false,
      error: 'Timeout — a sonda da origem não respondeu',
      errorCode: 'timeout',
    }), PROBE_RENDERER_TIMEOUT_MS)
  })
  return Promise.race([probe, timeout]).finally(() => clearTimeout(timer))
}

/** Probe com cache e deduplicação de pedidos simultâneos. `fresh` ignora o cache. */
export function probeStream(
  url: string,
  headers?: Record<string, string>,
  { fresh = false }: { fresh?: boolean } = {},
): Promise<StreamProbeResult> {
  // ADD-08: o stream é do próprio servidor; a sonda só faria o motor de
  // torrent começar o download antes de o player pedir.
  if (isServerStream(url)) return Promise.resolve({ ok: true })
  const key = cacheKey(url, headers)
  const now = Date.now()
  const cached = cache.get(key)
  if (!fresh && cached && now - cached.at < PROBE_CACHE_TTL_MS) return cached.result

  const result = runProbe(url, headers)
  cache.set(key, { at: now, result })
  if (cache.size > PROBE_CACHE_LIMIT) cache.delete(cache.keys().next().value!)
  void result.then(probe => {
    if (!probe.ok && cache.get(key)?.result === result) cache.delete(key)
  })
  return result
}

/** Antecipa o probe de um canal (hover/foco no card). Erros ficam silenciosos. */
export function prefetchProbe(channel: Pick<Channel, 'url' | 'headers'>): void {
  const url = channel.url?.trim()
  if (!url || /^(rtmp|rtsp)s?:/i.test(url)) return
  void probeStream(url, channel.headers)
}

export function clearProbeCache(): void {
  cache.clear()
}
