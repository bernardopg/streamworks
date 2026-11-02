import { apiProbe } from '@/api/client'
import type { Channel, StreamProbeResult } from '@/types'

// O probe valida a origem e descobre o Content-Type real antes do player, mas
// custava ~3 s em cada abertura. Resultados bons ficam em cache por alguns
// minutos (zapping e "voltar ao canal" reabrem o mesmo stream) e o card pode
// antecipá-lo ao receber hover/foco. Falhas nunca entram no cache: a próxima
// tentativa precisa testar a origem de novo.
export const PROBE_CACHE_TTL_MS = 3 * 60 * 1000
const PROBE_CACHE_LIMIT = 64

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
  return Promise.resolve().then(() => (window.electron?.streamProbe
    ? window.electron.streamProbe(url, ...(headers ? [headers] : []))
    : apiProbe(url))).catch((err): StreamProbeResult => ({
    ok: false,
    error: err instanceof Error ? err.message : String(err),
  }))
}

/** Probe com cache e deduplicação de pedidos simultâneos. `fresh` ignora o cache. */
export function probeStream(
  url: string,
  headers?: Record<string, string>,
  { fresh = false }: { fresh?: boolean } = {},
): Promise<StreamProbeResult> {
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
