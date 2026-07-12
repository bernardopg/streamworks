import type {
  BackendStateResponse,
  CategoriesResponse,
  ChannelGroupsResponse,
  ChannelsResponse,
  KodiStatusResponse,
  PresetsResponse,
} from '@/types'

// No Electron o renderer roda em origem própria e fala com o backend por URL
// absoluta; no navegador (PWA servida pelo próprio backend em /app/) tudo é
// mesma origem — URLs relativas, e o token de controle chega via cookie.
// Avaliado por chamada (não na importação) para refletir o preload/testes.
export function isElectron(): boolean {
  return typeof window !== 'undefined' && Boolean(window.electron)
}

export function apiBase(): string {
  return isElectron() ? 'http://127.0.0.1:8472' : ''
}

// Host exibido nos chips de status da UI: no navegador o backend é a própria
// origem que serve a PWA (porta configurável), não o padrão do Electron.
export function backendHost(): string {
  return isElectron() ? '127.0.0.1:8472' : window.location.host
}

function controlHeaders(): HeadersInit {
  const token = window.electron?.controlToken
  return token ? { 'X-IPTV-Control-Token': token } : {}
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${apiBase()}${path}`, {
    headers: controlHeaders(),
  })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

async function post<T>(path: string, payload?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}${path}`, {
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

export async function fetchChannelGroups(opts: {
  category?: string
  q?: string
  limit?: number
  offset?: number
} = {}): Promise<ChannelGroupsResponse> {
  const params = new URLSearchParams()
  if (opts.category) params.set('category', opts.category)
  if (opts.q) params.set('q', opts.q)
  if (opts.limit != null) params.set('limit', String(opts.limit))
  if (opts.offset != null) params.set('offset', String(opts.offset))
  const qs = params.toString()
  return get(`/api/channel-groups${qs ? '?' + qs : ''}`)
}

export interface CategoryBrandsResponse {
  ok: boolean
  category: string
  brands: { brand: string; count: number }[]
}

export async function fetchCategoryBrands(category: string): Promise<CategoryBrandsResponse> {
  return get(`/api/category-brands?category=${encodeURIComponent(category)}`)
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
// No navegador o equivalente é o /hls-proxy do backend Python (mesma origem).
export function proxyUrl(url: string): string {
  if (isElectron()) return `iptv://stream?url=${encodeURIComponent(url)}`
  return `${apiBase()}/hls-proxy?url=${encodeURIComponent(url)}`
}

// Alguns HLS live vêm com MPEG-TS + áudio MP2, combinação que o hls.js/MSE não
// estabiliza no Chromium. O main process concatena segmentos TS e entrega para
// mpegts.js como stream contínuo. Sem Electron não há relay HLS→TS: o fallback
// vai direto para o transcode do backend.
export function hlsTsProxyUrl(url: string): string {
  if (isElectron()) return `iptv://stream?mode=hls-ts&url=${encodeURIComponent(url)}`
  return hlsTranscodeProxyUrl(url)
}

// Último fallback para HLS com áudio fora do suporte do Chromium/MSE (ex.: MP2):
// ffmpeg copia o vídeo e transcodifica só o áudio para AAC em MP4 fragmentado.
export function hlsTranscodeProxyUrl(url: string): string {
  if (isElectron()) return `iptv://stream?mode=hls-transcode&url=${encodeURIComponent(url)}`
  return `${apiBase()}/stream-transcode?url=${encodeURIComponent(url)}`
}

// Probe da origem para o modo web — mesmo contrato do stream:probe do Electron.
export async function apiProbe(url: string): Promise<import('@/types').StreamProbeResult> {
  const res = await fetch(`${apiBase()}/api/probe?url=${encodeURIComponent(url)}`, {
    headers: controlHeaders(),
  })
  // O endpoint sempre responde JSON (ok:false com detalhes em erro upstream).
  return res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }))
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

// ── Estatísticas ─────────────────────────────────────────────────────────────

export interface StatsMetrics {
  sources_total: number;
  raw_files: number;
  merged_entries: number;
  normalized_entries: number;
  validated_entries: number;
  checked_entries: number;
  profiles_total: number;
  qos_recommendations: number;
  qos_excellent: number;
  predicted_high_risk: number;
  predicted_at_risk: number;
  live_streams: number;
  live_channels: number;
  live_programs_now: number;
}

export interface StatsHistoryPoint {
  date: string;
  success_rate: number;
  valid: number;
  total: number;
  merged: number;
}

export interface StatsResponse {
  ok: boolean;
  generated: boolean;
  stats: {
    today?: string;
    metrics?: StatsMetrics;
    history?: StatsHistoryPoint[];
    [k: string]: unknown;
  };
  latest_validation?: {
    today?: string;
    total_checked?: number;
    valid?: number;
    invalid?: number;
    source_ranking?: Array<{ source: string; valid: number; total: number; success_rate?: number }>;
    [k: string]: unknown;
  };
}

export async function fetchStats(): Promise<StatsResponse> {
  return get('/api/stats')
}

// ── Config (leitura + escrita whitelisted) ───────────────────────────────────

export type ConfigName = 'gui_settings' | 'sources' | 'filters' | 'blocked_hosts' | 'epgs'

export interface ConfigResponse {
  ok: boolean;
  name?: string;
  format?: 'json' | 'text';
  content?: unknown;
  error?: string;
}

export async function getConfig(name: ConfigName): Promise<ConfigResponse> {
  return get(`/api/config/${name}`)
}

export async function saveConfig(
  name: ConfigName,
  content: unknown,
): Promise<{ ok: boolean; name?: string; bytes?: number; error?: string }> {
  return post('/api/config/save', { name, content })
}
