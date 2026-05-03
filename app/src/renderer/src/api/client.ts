import type { ChannelsResponse, CategoriesResponse } from '@/types'

const BASE = 'http://127.0.0.1:8472'

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`)
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

export async function fetchCategories(): Promise<CategoriesResponse> {
  return get('/api/categories')
}

export async function fetchChannels(opts: {
  category?: string
  q?: string
  limit?: number
  offset?: number
} = {}): Promise<ChannelsResponse> {
  const params = new URLSearchParams()
  if (opts.category) params.set('category', opts.category)
  if (opts.q) params.set('q', opts.q)
  if (opts.limit != null) params.set('limit', String(opts.limit))
  if (opts.offset != null) params.set('offset', String(opts.offset))
  const qs = params.toString()
  return get(`/api/channels${qs ? '?' + qs : ''}`)
}

export async function apiPlay(url: string, title: string): Promise<void> {
  await fetch(`${BASE}/api/play`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url, title }),
  })
}

export async function apiStop(): Promise<void> {
  await fetch(`${BASE}/api/stop`, { method: 'POST' })
}

export function proxyUrl(url: string): string {
  return `${BASE}/hls-proxy?url=${encodeURIComponent(url)}`
}
