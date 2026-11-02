import { useEffect, useSyncExternalStore } from 'react'
import { fetchGuide } from '@/api/client'
import type { GuideProgramme } from '@/api/client'

// Guia "agora / a seguir". Cada card pede o seu `tvg_id`; os pedidos de um
// mesmo frame viram uma única chamada a `/api/guide` (até 200 ids). O
// resultado fica em cache por alguns minutos e, enquanto o backend ainda
// indexa os XMLTV, a consulta é repetida mais tarde.

export interface GuideEntry {
  now?: GuideProgramme
  next?: GuideProgramme
}

export const GUIDE_TTL_MS = 5 * 60 * 1000
export const GUIDE_RETRY_MS = 60 * 1000
const BATCH_DELAY_MS = 30
const BATCH_LIMIT = 200

interface CachedEntry {
  entry: GuideEntry | null
  expiresAt: number
}

const cache = new Map<string, CachedEntry>()
const pending = new Set<string>()
const inFlight = new Set<string>()
const listeners = new Set<() => void>()
let timer: number | null = null
let version = 0

function notify(): void {
  version += 1
  for (const listener of listeners) listener()
}

async function flush(): Promise<void> {
  timer = null
  const ids = [...pending].slice(0, BATCH_LIMIT)
  for (const id of ids) {
    pending.delete(id)
    inFlight.add(id)
  }
  if (pending.size > 0) schedule()
  if (ids.length === 0) return
  try {
    const response = await fetchGuide(ids)
    const now = Date.now()
    const ttl = response.ready ? GUIDE_TTL_MS : GUIDE_RETRY_MS
    for (const id of ids) {
      cache.set(id, { entry: response.guide?.[id] ?? null, expiresAt: now + ttl })
    }
  } catch {
    const retryAt = Date.now() + GUIDE_RETRY_MS
    for (const id of ids) cache.set(id, { entry: cache.get(id)?.entry ?? null, expiresAt: retryAt })
  } finally {
    for (const id of ids) inFlight.delete(id)
    notify()
  }
}

function schedule(): void {
  if (timer === null) timer = window.setTimeout(() => void flush(), BATCH_DELAY_MS)
}

export function requestGuide(ids: Iterable<string>): void {
  const now = Date.now()
  for (const id of ids) {
    if (!id || inFlight.has(id)) continue
    const cached = cache.get(id)
    if (cached && cached.expiresAt > now) continue
    pending.add(id)
  }
  if (pending.size > 0) schedule()
}

export function guideFor(id: string | undefined): GuideEntry | null {
  if (!id) return null
  const cached = cache.get(id)?.entry ?? null
  if (!cached) return null
  // Programa encerrado vira "nada agora": o próximo assume o lugar.
  const nowSeconds = Date.now() / 1000
  if (cached.now && cached.now.stop <= nowSeconds) {
    return cached.next && cached.next.start <= nowSeconds ? { now: cached.next } : { next: cached.next }
  }
  return cached
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** Programa atual/próximo de um `tvg_id`, buscado sob demanda e em lote. */
export function useGuide(id: string | undefined): GuideEntry | null {
  useSyncExternalStore(subscribe, () => version)
  useEffect(() => {
    if (id) requestGuide([id])
  }, [id])
  return guideFor(id)
}

export function formatClock(epochSeconds: number): string {
  return new Date(epochSeconds * 1000).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })
}

export function resetGuideCache(): void {
  cache.clear()
  pending.clear()
  inFlight.clear()
  if (timer !== null) window.clearTimeout(timer)
  timer = null
  notify()
}
