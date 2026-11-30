import { closeSync, fstatSync, mkdirSync, openSync, writeSync } from 'fs'
import { join } from 'path'
import { randomUUID } from 'crypto'

/**
 * Trilha de eventos compartilhada com o backend Python (`src/iptv_events.py`).
 *
 * O main process e o backend gravam no MESMO arquivo JSONL diário, carregando
 * o mesmo `boot_id`. É isso que permite a `streamworks diagnostics-report`
 * responder "o renderer quebrou porque o backend não subiu" sem reproduzir a
 * falha: os dois lados aparecem na mesma linha do tempo.
 *
 * Append de linha curta em modo `a` é atômico no Linux, então nenhum lock é
 * necessário entre Node e Python.
 */

export const BOOT_ID = randomUUID().replace(/-/g, '').slice(0, 16)

const MAX_FILE_BYTES = 16 * 1024 * 1024
const MAX_VALUE_CHARS = 220

const SENSITIVE_KEYS = new Set([
  'authorization',
  'token',
  'tokens',
  'bearer',
  'password',
  'secret',
  'url',
  'stream_url',
  'credential',
  'cookie',
  'x-streamworks-token',
  'x-streamworks-catalog-token',
])

export type EventStage =
  | 'process'
  | 'api'
  | 'contract'
  | 'network'
  | 'cache'
  | 'renderer'
  | 'pipeline'

export interface EventFields {
  correlationId?: string
  durationMs?: number
  ok?: boolean
  [key: string]: unknown
}

let eventsDir: string | null = null
let enabled = process.env.IPTV_EVENT_LOG !== '0'

/** Aponta a trilha para a raiz que o backend também usa (repo ou workspace). */
export function setEventsRoot(root: string | null): void {
  eventsDir = root ? join(root, 'logs', 'events') : null
}

export function setEventsEnabled(value: boolean): void {
  enabled = value
}

export function eventFilePath(now: Date = new Date()): string | null {
  if (!eventsDir) return null
  return join(eventsDir, `events-${now.toISOString().slice(0, 10)}.jsonl`)
}

export function sanitizeValue(value: unknown): unknown {
  if (value === null || typeof value === 'boolean' || typeof value === 'number') {
    return value
  }
  const text = String(value).replace(/\n/g, '\\n').replace(/\r/g, '\\r')
  return text.length > MAX_VALUE_CHARS ? `${text.slice(0, MAX_VALUE_CHARS - 1)}…` : text
}

export function buildEvent(
  stage: EventStage,
  event: string,
  fields: EventFields = {},
  now: Date = new Date(),
): Record<string, unknown> {
  const { correlationId, durationMs, ok, ...rest } = fields
  const payload: Record<string, unknown> = {
    ts: now.toISOString().replace('Z', '+00:00'),
    stage,
    event,
    boot_id: BOOT_ID,
    pid: process.pid,
    source: 'electron',
  }
  if (correlationId) payload.correlation_id = sanitizeValue(correlationId)
  if (typeof durationMs === 'number') payload.duration_ms = Math.round(durationMs * 1000) / 1000
  if (typeof ok === 'boolean') payload.ok = ok
  for (const [key, value] of Object.entries(rest)) {
    payload[key] = SENSITIVE_KEYS.has(key.toLowerCase()) ? '[redacted]' : sanitizeValue(value)
  }
  return payload
}

/** Grava um evento. Nunca lança: telemetria não pode derrubar o Hub. */
export function emitEvent(stage: EventStage, event: string, fields: EventFields = {}): void {
  if (!enabled) return
  const target = eventFilePath()
  if (!target) return
  try {
    mkdirSync(join(target, '..'), { recursive: true })
    // O limite é conferido no mesmo descritor que recebe a escrita: um stat
    // pelo caminho antes do append abriria corrida se o arquivo fosse trocado
    // entre as duas chamadas.
    const fd = openSync(target, 'a', 0o600)
    try {
      if (fstatSync(fd).size >= MAX_FILE_BYTES) return
      writeSync(fd, `${JSON.stringify(buildEvent(stage, event, fields))}\n`, null, 'utf-8')
    } finally {
      closeSync(fd)
    }
  } catch {
    return
  }
}
