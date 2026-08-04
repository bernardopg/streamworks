import { afterEach, describe, expect, it } from 'vitest'
import { mkdtempSync, readFileSync, rmSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'
import {
  BOOT_ID,
  buildEvent,
  emitEvent,
  eventFilePath,
  sanitizeValue,
  setEventsEnabled,
  setEventsRoot,
} from './events'

const roots: string[] = []

function useTempRoot(): string {
  const root = mkdtempSync(join(tmpdir(), 'sw-events-'))
  roots.push(root)
  setEventsRoot(root)
  setEventsEnabled(true)
  return root
}

afterEach(() => {
  setEventsRoot(null)
  setEventsEnabled(true)
  while (roots.length) rmSync(roots.pop() as string, { recursive: true, force: true })
})

function readLines(root: string): Record<string, unknown>[] {
  const file = eventFilePath()
  expect(file).toBe(join(root, 'logs', 'events', `events-${new Date().toISOString().slice(0, 10)}.jsonl`))
  return readFileSync(file as string, 'utf-8')
    .split('\n')
    .filter(Boolean)
    .map((line) => JSON.parse(line) as Record<string, unknown>)
}

describe('trilha de eventos do main process', () => {
  it('grava JSONL uma linha por evento no mesmo diretório do backend', () => {
    const root = useTempRoot()
    emitEvent('process', 'boot_ready', { ok: true, durationMs: 1234.5678 })
    emitEvent('renderer', 'console_error', { ok: false, error: 'boom' })
    const lines = readLines(root)
    expect(lines).toHaveLength(2)
    expect(lines[0]).toMatchObject({
      stage: 'process',
      event: 'boot_ready',
      ok: true,
      duration_ms: 1234.568,
      source: 'electron',
      boot_id: BOOT_ID,
    })
    expect(lines[1]).toMatchObject({ stage: 'renderer', event: 'console_error', ok: false })
  })

  it('usa timestamp com offset explícito, como o backend Python', () => {
    const payload = buildEvent('api', 'request', {}, new Date('2026-08-04T01:02:03.456Z'))
    expect(payload.ts).toBe('2026-08-04T01:02:03.456+00:00')
  })

  it('redige campos sensíveis e corta valores longos', () => {
    const payload = buildEvent('network', 'sync', {
      url: 'http://user:secret@example.com/list.m3u',
      token: 'abc',
      note: 'x'.repeat(500),
    })
    expect(payload.url).toBe('[redacted]')
    expect(payload.token).toBe('[redacted]')
    expect(String(payload.note)).toHaveLength(220)
    expect(String(payload.note).endsWith('…')).toBe(true)
  })

  it('não quebra linha do JSONL quando o valor tem quebra de linha', () => {
    expect(sanitizeValue('a\nb\rc')).toBe('a\\nb\\rc')
  })

  it('vira no-op sem raiz configurada ou com a trilha desligada', () => {
    setEventsRoot(null)
    expect(() => emitEvent('process', 'boot_ready')).not.toThrow()
    expect(eventFilePath()).toBeNull()

    const root = useTempRoot()
    setEventsEnabled(false)
    emitEvent('process', 'boot_ready')
    expect(() => readLines(root)).toThrow()
  })
})
