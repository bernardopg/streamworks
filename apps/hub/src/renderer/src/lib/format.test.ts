import { describe, expect, it } from 'vitest'
import { formatDuration, relativeTime } from './format'

describe('format', () => {
  it('formata durações', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(-1)).toBe('—')
    expect(formatDuration(42.4)).toBe('42s')
    expect(formatDuration(720)).toBe('12min')
    expect(formatDuration(7500)).toBe('2h 05min')
  })

  it('formata tempo relativo no passado e no futuro', () => {
    const now = Date.parse('2026-09-22T12:00:00Z')
    expect(relativeTime(undefined, now)).toBe('—')
    expect(relativeTime('ontem', now)).toBe('ontem')
    expect(relativeTime('2026-09-22T12:00:30Z', now)).toBe('em 30s')
    expect(relativeTime('2026-09-22T11:40:00Z', now)).toBe('há 20min')
    expect(relativeTime('2026-09-22T15:00:00Z', now)).toBe('em 3h')
    expect(relativeTime('2026-09-19T12:00:00Z', now)).toBe('há 3d')
  })
})
