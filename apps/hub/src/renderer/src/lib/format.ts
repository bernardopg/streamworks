/** Duração curta em pt-BR: "45s", "12min", "2h 05min". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '—'
  if (seconds < 60) return `${Math.round(seconds)}s`
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes}min`
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}min`
}

/** Distância até agora: "há 3h" no passado, "em 20min" no futuro. */
export function relativeTime(value: string | null | undefined, now = Date.now()): string {
  if (!value) return '—'
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return value
  const delta = Math.round((timestamp - now) / 1000)
  const abs = Math.abs(delta)
  const span = abs < 60 ? `${abs}s`
    : abs < 3600 ? `${Math.floor(abs / 60)}min`
    : abs < 172_800 ? `${Math.floor(abs / 3600)}h`
    : `${Math.floor(abs / 86_400)}d`
  return delta >= 0 ? `em ${span}` : `há ${span}`
}

/** Posição de reprodução: "4:05" ou "1:02:09". */
export function formatPlaybackClock(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00'
  const total = Math.floor(seconds)
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const remainder = total % 60
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`
    : `${minutes}:${String(remainder).padStart(2, '0')}`
}
