import type {
  BackendStateResponse,
  CategoriesResponse,
  ChannelsResponse,
  KodiStatusResponse,
  PresetsResponse,
} from '@/types'

const PYTHON_API = 'http://127.0.0.1:8472'

function controlHeaders(): HeadersInit {
  const token = window.electron?.controlToken
  return token ? { 'X-IPTV-Control-Token': token } : {}
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${PYTHON_API}${path}`, {
    headers: controlHeaders(),
  })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

async function post<T>(path: string, payload?: unknown): Promise<T> {
  const res = await fetch(`${PYTHON_API}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...controlHeaders() },
    body: payload == null ? undefined : JSON.stringify(payload),
  })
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

export async function fetchBackendState(): Promise<BackendStateResponse> {
  return get('/api/state')
}

export async function fetchKodiStatus(): Promise<KodiStatusResponse> {
  return get('/api/kodi/status')
}

export async function fetchValidationPresets(): Promise<PresetsResponse> {
  return get('/api/presets')
}

export async function apiPlay(url: string, title: string): Promise<void> {
  await post('/api/play', { url, title })
}

export async function apiStop(): Promise<void> {
  await post('/api/stop')
}

// Roteia o stream pelo handler nativo iptv:// registrado no processo principal.
// Usa net.fetch do Electron: segue redirects, HTTP/2, sem restrições CORS/CSP.
export function proxyUrl(url: string): string {
  return `iptv://stream?url=${encodeURIComponent(url)}`
}

export interface PlaylistStatusResponse {
  ok: boolean;
  functional_exists: boolean;
  normalized_exists: boolean;
  mtime: number;
  age_seconds: number;
}

export interface ValidateStatusResponse {
  ok: boolean;
  running: boolean;
  started?: number;
  preset?: string;
  log: string[];
  exitcode?: number;
}

export async function fetchPlaylistStatus(): Promise<PlaylistStatusResponse> {
  return get('/api/playlist-status')
}

export async function startValidate(preset = 'fast'): Promise<{ ok: boolean; message?: string }> {
  return post('/api/validate', { preset })
}

export async function fetchValidateStatus(): Promise<ValidateStatusResponse> {
  return get('/api/validate/status')
}

export async function cancelJob(): Promise<{ ok: boolean; message?: string }> {
  return post('/api/cancel')
}

// ── Pipeline steps ─────────────────────────────────────────────────────────

export interface PipelineJobResponse {
  ok: boolean;
  message?: string;
}

export async function apiUpdate(): Promise<PipelineJobResponse> {
  return post('/api/update')
}

export async function apiFetch(): Promise<PipelineJobResponse> {
  return post('/api/fetch')
}

export async function apiMerge(): Promise<PipelineJobResponse> {
  return post('/api/merge')
}

export async function apiNormalize(): Promise<PipelineJobResponse> {
  return post('/api/normalize')
}

export async function apiProfiles(): Promise<PipelineJobResponse> {
  return post('/api/profiles')
}

export async function apiArchive(): Promise<PipelineJobResponse> {
  return post('/api/archive')
}

export async function apiDashboard(): Promise<PipelineJobResponse> {
  return post('/api/dashboard')
}

// ── Kodi ───────────────────────────────────────────────────────────────────

export interface KodiActionResponse {
  ok: boolean;
  kodi?: import('@/types').KodiStatus;
  message?: string;
}

export async function apiKodiSetup(opts: {
  list_path?: string;
  playlist_url?: string;
  remote?: boolean;
  control_room_url?: string;
  epg_url?: string;
} = {}): Promise<KodiActionResponse> {
  return post('/api/kodi/setup', opts)
}

export async function apiKodiInstallAddon(opts: {
  source?: string;
} = {}): Promise<KodiActionResponse> {
  return post('/api/kodi/install-addon', opts)
}

export async function apiKodiInstallInputstreams(opts: {
  source_root?: string;
} = {}): Promise<KodiActionResponse> {
  return post('/api/kodi/install-inputstreams', opts)
}
