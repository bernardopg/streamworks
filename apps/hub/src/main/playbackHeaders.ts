import { randomUUID } from 'node:crypto'

export type PlaybackHeaders = Record<string, string>

export const UPSTREAM_HEADERS = {
  'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
  Accept: '*/*',
  'Accept-Encoding': 'identity',
  Connection: 'keep-alive',
}

const names: Record<string, string> = {
  'user-agent': 'User-Agent', referer: 'Referer', referrer: 'Referer',
  origin: 'Origin', cookie: 'Cookie',
}

export function sanitizePlaybackHeaders(input: unknown): PlaybackHeaders {
  const headers: PlaybackHeaders = {}
  if (!input || typeof input !== 'object' || Array.isArray(input)) return headers
  for (const [name, value] of Object.entries(input)) {
    const key = name.trim().toLowerCase().replace(/^http-/, '')
    const canonical = Object.hasOwn(names, key) ? names[key] : undefined
    if (!canonical || typeof value !== 'string' || Array.from(value).some(char => char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127)) continue
    const clean = value.trim().replace(/^"|"$/g, '')
    if (clean && clean.length <= 2048) headers[canonical] = clean
  }
  return headers
}

export function upstreamHeaders(input: unknown): PlaybackHeaders {
  return { ...UPSTREAM_HEADERS, ...sanitizePlaybackHeaders(input) }
}

// Tokens opacos evitam cookies/Referer nas URLs reescritas. A memória é limitada;
// perder um contexto deve falhar explicitamente, nunca trocar pelos defaults.
export class PlaybackContexts {
  private readonly entries = new Map<string, PlaybackHeaders>()
  constructor(private readonly limit = 128) {}

  create(input: unknown): string | undefined {
    const headers = sanitizePlaybackHeaders(input)
    if (!Object.keys(headers).length) return undefined
    const token = randomUUID()
    this.entries.set(token, headers)
    if (this.entries.size > this.limit) this.entries.delete(this.entries.keys().next().value!)
    return token
  }

  get(token: string): PlaybackHeaders | undefined {
    const headers = this.entries.get(token)
    if (!headers) return undefined
    this.entries.delete(token)
    this.entries.set(token, headers)
    return { ...headers }
  }
}

export function resolveSegmentUrl(segment: string, base: URL): string {
  try { return new URL(segment, base).toString() } catch { return segment }
}

export function rewriteHlsManifest(manifest: string, baseUrl: string, context?: string): string {
  let base: URL
  try { base = new URL(baseUrl) } catch { return manifest }
  const proxy = (uri: string) => `iptv://stream?url=${encodeURIComponent(resolveSegmentUrl(uri, base))}${context ? `&context=${encodeURIComponent(context)}` : ''}`
  return manifest.split('\n').map(line => {
    const trimmed = line.trim()
    if (!trimmed) return line
    if (trimmed.startsWith('#')) return line.replace(/URI="([^"]+)"/g, (_match, uri: string) => `URI="${proxy(uri)}"`)
    return proxy(trimmed)
  }).join('\n')
}

export function ffmpegHeaderLines(headers: PlaybackHeaders): string {
  return Object.entries(headers).filter(([key]) => key.toLowerCase() !== 'connection')
    .map(([key, value]) => `${key}: ${value}`).join('\r\n')
}

export function mpvHeaderArgs(input: unknown): string[] {
  return Object.entries(sanitizePlaybackHeaders(input)).map(([key, value]) =>
    key === 'User-Agent' ? `--user-agent=${value}` : `--http-header-fields-append=${key}: ${value}`,
  )
}

/**
 * Canal ao vivo no mpv: reabre quando a origem encerra a transmissão. `inf`, e
 * não `force`: com a origem recusando, `force` repete o pedido sem pausa.
 * `reconnect_streamed` só em MPEG-TS: em lista HLS sem Content-Length o FFmpeg
 * confunde o fim da lista com queda e a pede de novo sem pausa.
 */
export function mpvLiveArgs(live: unknown, url: string): string[] {
  if (live !== true) return []
  const ts = /\.(ts|m2ts|mpegts)($|[?#])/i.test(url)
  return ['--loop-playlist=inf', ...(ts ? ['--stream-lavf-o-append=reconnect_streamed=1'] : [])]
}
