/**
 * AUD-19: o Hub relata ao backend se cada reprodução abriu.
 *
 * Uma tentativa é o usuário abrir um canal ou título (ou pedir "Tentar
 * novamente"). Ela termina em `started`, quando o player chega ao primeiro
 * quadro, ou em `failed`, quando o Hub desiste depois de tentar as outras
 * fontes. O evento não leva URL nem título: só o tipo, o tempo até o primeiro
 * quadro e uma classe curta do erro. O backend soma por run e o funil do run
 * mostra a taxa de sucesso.
 *
 * Quem abriu relata ainda um `ended` ao terminar (PIPE-08): tempo assistido,
 * travadas, tempo parado e trocas automáticas de fonte (`watchMeter.ts`).
 *
 * Os eventos esperam num lote guardado no `localStorage` e saem alguns
 * segundos depois, ou na hora em que a página fecha. Resposta perdida não
 * conta duas vezes: o backend descarta o `id` repetido.
 */
import { isElectron, sendPlaybackEvents } from '@/api/client'
import type { WatchSummary } from '@/lib/watchMeter'

export type PlaybackKind = 'live' | 'vod'

export interface PlaybackEvent {
  id: string
  kind: PlaybackKind
  outcome: 'started' | 'failed' | 'ended'
  client: string
  startup_ms?: number
  error?: string
  watched_ms?: number
  stalled_ms?: number
  stalls?: number
  switches?: number
}

const STORAGE_KEY = 'streamworks.playback-events'
/** Lote máximo que o backend aceita por pedido. */
export const MAX_BATCH = 200
/** Sem backend por muito tempo, os mais antigos saem para o lote não crescer. */
export const MAX_PENDING = 500
export const FLUSH_DELAY_MS = 5000

// O Chromium chama os ouvintes de `window` na ordem de registro, mesmo os de
// captura. Quem ainda tem o que relatar entra aqui e roda antes do envio.
const closers = new Set<() => void>()

let timer: ReturnType<typeof setTimeout> | null = null
let sending = false

function eventId(): string {
  // `crypto.randomUUID` só existe em contexto seguro; a PWA na LAN roda em http.
  const bytes = new Uint8Array(12)
  crypto.getRandomValues(bytes)
  return 'h' + Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
}

function load(): PlaybackEvent[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '[]')
    return Array.isArray(parsed) ? (parsed as PlaybackEvent[]) : []
  } catch {
    return []
  }
}

function save(events: PlaybackEvent[]): void {
  try {
    if (events.length) localStorage.setItem(STORAGE_KEY, JSON.stringify(events))
    else localStorage.removeItem(STORAGE_KEY)
  } catch {
    // Armazenamento cheio ou bloqueado: o evento se perde, a reprodução não.
  }
}

/** Classe curta e segura para o backend: minúsculas, dígitos e `_.-`. */
export function errorClass(value: string): string {
  const cleaned = value.toLowerCase().replace(/[^a-z0-9_.-]+/g, '_').replace(/^[_.-]+/, '').slice(0, 40)
  return cleaned || 'desconhecido'
}

export function pendingPlaybackEvents(): PlaybackEvent[] {
  return load()
}

export function reportPlayback(
  event: { kind: PlaybackKind; outcome: 'started'; startupMs: number }
    | { kind: PlaybackKind; outcome: 'failed'; error: string }
    | { kind: PlaybackKind; outcome: 'ended'; watch: WatchSummary },
): void {
  const entry: PlaybackEvent = {
    id: eventId(),
    kind: event.kind,
    outcome: event.outcome,
    client: isElectron() ? 'hub' : 'pwa',
  }
  if (event.outcome === 'started') entry.startup_ms = Math.max(0, Math.round(event.startupMs))
  else if (event.outcome === 'failed') entry.error = errorClass(event.error)
  else {
    entry.watched_ms = event.watch.watchedMs
    entry.stalled_ms = event.watch.stalledMs
    entry.stalls = event.watch.stalls
    entry.switches = event.watch.switches
  }
  save([...load(), entry].slice(-MAX_PENDING))
  if (timer === null) {
    timer = setTimeout(() => {
      timer = null
      void flushPlaybackEvents()
    }, FLUSH_DELAY_MS)
  }
}

/**
 * Manda o que estiver pendente. Resposta 2xx ou 4xx de lote recusado tira o
 * lote da fila; sem resposta, 401 ou 5xx guarda para a próxima vez.
 */
export async function flushPlaybackEvents(keepalive = false): Promise<void> {
  if (sending) return
  const batch = load().slice(0, MAX_BATCH)
  if (!batch.length) return
  sending = true
  try {
    const status = await sendPlaybackEvents(batch, keepalive)
    const delivered = (status >= 200 && status < 300) || status === 400 || status === 413
    if (delivered) {
      const sent = new Set(batch.map(e => e.id))
      save(load().filter(e => !sent.has(e.id)))
    }
  } finally {
    sending = false
  }
}

/** Roda `close` quando a página fecha, antes do envio do lote; devolve a função que desliga. */
export function beforePageHide(close: () => void): () => void {
  closers.add(close)
  return () => { closers.delete(close) }
}

/** Liga o envio ao fechar a página; devolve a função que desliga. */
export function installPlaybackReportFlush(): () => void {
  const onHide = () => {
    closers.forEach(close => close())
    void flushPlaybackEvents(true)
  }
  window.addEventListener('pagehide', onHide)
  void flushPlaybackEvents()
  return () => window.removeEventListener('pagehide', onHide)
}

/** Só para testes: zera o temporizador e a trava de envio. */
export function resetPlaybackReportForTests(): void {
  if (timer !== null) clearTimeout(timer)
  timer = null
  sending = false
}
