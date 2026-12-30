import { livePlaylists } from '@/lib/livePlaylists'
import type {
  ActivateRunResponse,
  BackendStateResponse,
  CategoriesResponse,
  ChannelGroup,
  ChannelGroupsResponse,
  ChannelsResponse,
  DebridStream,
  KodiStatusResponse,
  OperationsOverviewResponse,
  PresetsResponse,
  RemoteStatusResponse,
  ResolverStream,
  RunHistoryResponse,
  RunInsights,
  TitleRef,
  VodEpisodesResponse,
  VodItem,
  VodSource,
  VodListResponse,
  VodSeries,
  VodSummary,
} from '@/types'
import { isAppleMobile } from '@/lib/media'
import type { AddonSection } from '@/lib/cinemaSections'

// No Electron o renderer roda em origem própria e fala com o backend por URL
// absoluta; no navegador (PWA servida pelo próprio backend em /app/) tudo é
// mesma origem — URLs relativas, e o token de controle chega via cookie.
// Avaliado por chamada (não na importação) para refletir o preload/testes.
export function isElectron(): boolean {
  return typeof window !== 'undefined' && Boolean(window.electron)
}

export function apiBase(): string {
  return isElectron() ? (window.electron!.backendUrl ?? 'http://127.0.0.1:8472') : ''
}

/** ADD-10: vídeo, legenda e capa de um servidor remoto, pelo proxy com bilhete. */
export const REMOTE_STREAM_PATH = '/api/addons/remote/'
/**
 * Diz ao servidor que este cliente abre `REMOTE_STREAM_PATH`. Sem isso a fonte
 * vem com `playable: false`, para o aplicativo que ainda não o conhece.
 */
const REMOTE_CLIENT = 'remote=1'

/**
 * ADD-17: capa ou fundo de lista do usuário. Painel de IPTV publica imagem em
 * `http`, que a CSP do Hub (e o navegador, em página `https`) não carrega; o
 * servidor busca as que estão nas listas e devolve pela própria origem.
 */
export function listImage(url: string | undefined | null): string {
  const value = (url ?? '').trim()
  // ADD-10: capa de servidor remoto; o servidor devolve só o caminho.
  if (value.startsWith(REMOTE_STREAM_PATH)) return `${apiBase()}${value}`
  if (!/^http:\/\//i.test(value)) return value
  return `${apiBase()}/api/logo-proxy?url=${encodeURIComponent(value)}`
}

// Host exibido nos chips de status da UI: no navegador o backend é a própria
// origem que serve a PWA (porta configurável), não o padrão do Electron.
export function backendHost(): string {
  return isElectron() ? new URL(apiBase()).host : window.location.host
}

function controlHeaders(): HeadersInit {
  const token = window.electron?.controlToken
  return token ? { 'X-IPTV-Control-Token': token } : {}
}

async function decodeResponse<T>(res: Response): Promise<T> {
  const payload = await Promise.resolve(res.json()).catch(() => null) as Record<string, unknown> | null
  if (!res.ok) {
    const detail = payload && (payload.error || payload.message)
    // A explicação do servidor basta; o código só aparece quando não há outra.
    throw new Error(typeof detail === 'string' && detail ? detail : `HTTP ${res.status}`)
  }
  if (payload === null) throw new Error('Resposta JSON inválida do backend')
  return payload as T
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  if (/^\/api\/(?:categories|category-brands|channel-groups|guide\/now)(?:\?|$)/.test(path)) {
    const selection = livePlaylists().join(',') || 'none'
    path += `${path.includes('?') ? '&' : '?'}playlists=${encodeURIComponent(selection)}`
  }
  const res = await fetch(`${apiBase()}${path}`, {
    headers: controlHeaders(),
    credentials: 'include',
    ...(signal ? { signal } : {}),
  })
  return decodeResponse<T>(res)
}

/** `keepalive` deixa o pedido terminar com a página fechando (corpo de até 64 KB). */
async function post<T>(path: string, payload?: unknown, signal?: AbortSignal, keepalive = false): Promise<T> {
  const res = await fetch(`${apiBase()}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...controlHeaders() },
    credentials: 'include',
    body: payload == null ? undefined : JSON.stringify(payload),
    ...(keepalive ? { keepalive } : {}),
    ...(signal ? { signal } : {}),
  })
  return decodeResponse<T>(res)
}

export async function fetchCategories(signal?: AbortSignal): Promise<CategoriesResponse> {
  return get('/api/categories', signal)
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

/** Filtros do índice único de canais (servidor com `channel_index`). */
export interface CatalogFilters {
  /** Categoria (slug do índice: esportes, filmes...). */
  genre?: string
  quality?: string
  format?: string
  /** `''` = funcionando (padrão do servidor), `all` = todas. */
  health?: string
  /** `''` = livre (padrão), `1` = só +18, `all` = ambos. */
  adult?: string
}

export async function fetchChannelGroups(opts: CatalogFilters & {
  category?: string
  q?: string
  brand?: string
  sport?: string
  country?: string
  sort?: 'country'
  limit?: number
  offset?: number
} = {}): Promise<ChannelGroupsResponse> {
  const params = new URLSearchParams()
  if (opts.category) params.set('category', opts.category)
  if (opts.q) params.set('q', opts.q)
  // O filtro de marca precisa do servidor: filtrar só as páginas já baixadas
  // mostrava um SporTV de 5 e parava de paginar.
  if (opts.brand) params.set('brand', opts.brand)
  if (opts.sport) params.set('sport', opts.sport)
  if (opts.country != null) params.set('country', opts.country)
  for (const key of ['genre', 'quality', 'format', 'health', 'adult'] as const) {
    const value = opts[key]
    if (value) params.set(key, value)
  }
  if (opts.sort) params.set('sort', opts.sort)
  if (opts.limit != null) params.set('limit', String(opts.limit))
  if (opts.offset != null) params.set('offset', String(opts.offset))
  // Formato compacto: ~36% do peso do completo (primária não se repete e só
  // ela traz logos candidatos). Backends antigos ignoram e mandam o completo.
  params.set('compact', '1')
  const response = await get<ChannelGroupsResponse>(`/api/channel-groups?${params.toString()}`)
  if (Array.isArray(response.groups)) {
    response.groups = response.groups.map(expandCompactGroup)
  }
  return response
}

/** Reconstrói os campos que o modo `compact=1` omite por serem redundantes. */
export function expandCompactGroup(group: ChannelGroup): ChannelGroup {
  const variants = group.variants ?? []
  const primary = group.primary ?? variants[0]
  if (!primary) return group
  return {
    ...group,
    primary,
    variants,
    logo_candidates: group.logo_candidates ?? primary.logo_candidates,
  }
}

/** Grupos atuais por chave de grupo (favoritos novos) ou id de variante (antigos). */
export async function lookupChannelGroups(keys: string[]): Promise<Record<string, ChannelGroup>> {
  const unique = [...new Set(keys.filter(Boolean))].slice(0, 500)
  if (unique.length === 0) return {}
  const response = await get<{ ok: boolean; groups?: Record<string, ChannelGroup> }>(
    `/api/channel-groups/lookup?keys=${encodeURIComponent(unique.join(','))}`,
  )
  const groups: Record<string, ChannelGroup> = {}
  for (const [key, group] of Object.entries(response.groups ?? {})) groups[key] = expandCompactGroup(group)
  return groups
}

export interface GuideProgramme {
  title: string
  start: number
  stop: number
  description?: string
}

export interface GuideResponse {
  ok: boolean
  ready: boolean
  loading?: boolean
  guide: Record<string, { now?: GuideProgramme; next?: GuideProgramme }>
}

export interface GuideNowItem {
  group: ChannelGroup
  now?: GuideProgramme
  next?: GuideProgramme
}

export interface GuideNowSection {
  slug: string
  title: string
  /** Canais com programa no ar; `live` traz só os primeiros. */
  total: number
  live: GuideNowItem[]
  upcoming: GuideNowItem[]
}

export interface GuideNowResponse {
  ok: boolean
  ready: boolean
  loading?: boolean
  now: number
  sections: GuideNowSection[]
}

/** O que está no ar agora, por categoria, e os próximos programas de esporte. */
export async function fetchGuideNow(signal?: AbortSignal): Promise<GuideNowResponse> {
  const response = await get<GuideNowResponse>('/api/guide/now', signal)
  const expand = (item: GuideNowItem): GuideNowItem => ({ ...item, group: expandCompactGroup(item.group) })
  return {
    ...response,
    sections: (response.sections ?? []).map(section => ({
      ...section,
      live: (section.live ?? []).map(expand),
      upcoming: (section.upcoming ?? []).map(expand),
    })),
  }
}

export async function fetchGuide(ids: string[], signal?: AbortSignal): Promise<GuideResponse> {
  return get(`/api/guide?ids=${encodeURIComponent(ids.join(','))}`, signal)
}

export interface PreferencesDocument {
  workspace?: import('@/lib/workspace').Workspace
  updated_at: number
  favorites: unknown[]
  history: unknown[]
  /** Campo da 1.28. Nulo no envio: o servidor atual o ignora e o 1.28 recusa o documento. */
  vod_progress: Record<string, unknown> | null
  /** ADD-11: progresso por título; servidor antigo não manda. */
  progress?: Record<string, ProgressRecord>
}

/** Um título no documento sincronizado. Sem URL de stream. */
export interface ProgressRecord extends TitleRef {
  updated_at: number
  deleted?: boolean
  position?: number
  duration?: number
  finished?: boolean
  kind?: string
  title?: string
  logo?: string
  /** Outras fontes do mesmo título no catálogo. */
  ids?: string[]
}

/**
 * AUD-19: manda ao backend se cada reprodução abriu. Devolve o status HTTP
 * (0 sem resposta) para quem chama decidir entre apagar e guardar o lote.
 * `keepalive` deixa o pedido terminar mesmo com a página fechando.
 */
export async function sendPlaybackEvents(events: unknown[], keepalive = false): Promise<number> {
  try {
    const res = await fetch(`${apiBase()}/api/playback-events`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...controlHeaders() },
      credentials: 'include',
      body: JSON.stringify({ events }),
      keepalive,
    })
    return res.status
  } catch {
    return 0
  }
}

export async function fetchPreferences(): Promise<{ ok: boolean; preferences: PreferencesDocument; revision?: string }> {
  return get('/api/preferences')
}

export async function savePreferences(
  preferences: PreferencesDocument,
  /** A lista de favoritos que este aparelho leu; se ela mudou, o servidor não a troca. */
  revision?: string,
): Promise<{ ok: boolean; saved: boolean; preferences: PreferencesDocument; revision?: string }> {
  return post('/api/preferences', { preferences, ...(revision ? { revision } : {}) })
}

/**
 * Grava só o progresso, durante a reprodução. A resposta diz como ficou cada
 * título: a marca que o servidor aceitou ou o registro mais novo de outro aparelho.
 */
export async function saveProgress(
  progress: Record<string, ProgressRecord>,
  keepalive = false,
): Promise<{ ok: boolean; progress?: Record<string, ProgressRecord> }> {
  return post('/api/preferences', { progress }, undefined, keepalive)
}

export interface TrackingService {
  id: string
  name: string
  /** O Client ID está definido em Segredos. */
  configured: boolean
  keys: string[]
  connected: boolean
  enabled: boolean
  needs_login: boolean
  /** Eventos esperando o serviço voltar. */
  pending: number
  error: string
}

export interface TrackingTitle {
  kind: 'movie' | 'series'
  title: string
  year: number | null
  imdb: string
  tmdb: number | null
}

export async function fetchTracking(): Promise<{ ok: boolean; services: TrackingService[] }> {
  return get('/api/tracking')
}

export async function connectTracking(service: string): Promise<{
  ok: boolean; user_code: string; verification_url: string; expires_in: number; interval: number
}> {
  return post('/api/tracking/connect', { service })
}

export async function pollTracking(service: string): Promise<{
  ok: boolean; status: 'pending' | 'connected' | 'denied' | 'expired' | 'cancelled'; interval?: number
}> {
  return post('/api/tracking/poll', { service })
}

export async function updateTracking(service: string, enabled: boolean): Promise<{ ok: boolean; services: TrackingService[] }> {
  return post('/api/tracking/update', { service, enabled })
}

/** Desiste do login em curso; a conta já conectada fica como está. */
export async function cancelTracking(service: string): Promise<{ ok: boolean; services: TrackingService[] }> {
  return post('/api/tracking/cancel', { service })
}

/** Apaga a conta e a fila. */
export async function disconnectTracking(service: string): Promise<{ ok: boolean; services: TrackingService[] }> {
  return post('/api/tracking/disconnect', { service })
}

export interface ScrobbleEvent {
  action: 'start' | 'pause' | 'stop'
  key: string
  session: string
  progress: ProgressRecord
}

export async function sendScrobble(event: ScrobbleEvent, keepalive = false): Promise<{ ok: boolean; accepted: number }> {
  return post('/api/tracking/scrobble', event, undefined, keepalive)
}

export async function fetchWatchlist(service: string): Promise<{ ok: boolean; items: TrackingTitle[] }> {
  return get(`/api/tracking/watchlist?service=${encodeURIComponent(service)}`)
}

export async function exportLibrary(): Promise<Record<string, unknown>> {
  return get('/api/library/export')
}

export interface LibraryImportSummary {
  ok: boolean
  applied: boolean
  /** `waiting`: sem canal no catálogo ou sem vaga; entra na lista quando houver. */
  favorites: { new: number; existing: number; waiting: number; over_limit: number }
  progress: { new: number; updated: number; unchanged: number; over_limit: number }
  /** Itens do arquivo que não têm um formato válido. */
  ignored: number
  addons: { id: string; name: string; url: string; state: 'new' | 'installed' | 'needs_url' }[]
}

/** Sem `apply`, só confere o arquivo e diz o que mudaria. */
export async function importLibrary(document: unknown, apply = false): Promise<LibraryImportSummary> {
  return post('/api/library/import', { document, apply })
}

/** HUB-F5-ANDROID: credencial por aparelho (o segredo só volta na criação). */
export interface DeviceRecord {
  id: string
  label: string
  scopes: string[]
  created_at: number
  last_used_at: number | null
  revoked_at: number | null
}

export async function listDevices(): Promise<{ ok: boolean; devices: DeviceRecord[]; error?: string }> {
  return get('/api/devices')
}

export async function createDevice(
  label: string,
  scopes: string[] = ['catalog', 'preferences'],
): Promise<{ ok: boolean; device?: DeviceRecord; token?: string; error?: string }> {
  return post('/api/devices', { label, scopes })
}

export async function revokeDevice(id: string): Promise<{ ok: boolean; revoked?: boolean; error?: string }> {
  return post('/api/devices/revoke', { id })
}

export interface FacetValue {
  value: string
  label: string
  count: number
}

/** Contagens por filtro; só o servidor com índice único as envia. */
export type CatalogFacets = Partial<Record<
  'genre' | 'country' | 'quality' | 'format' | 'health' | 'adult' | 'sport' | 'brand',
  FacetValue[]
>>

export interface CategoryBrandsResponse {
  ok: boolean
  category: string
  brands: { brand: string; count: number; kind?: 'sport' | 'brand' }[]
  facets?: CatalogFacets
}

export async function fetchCategoryBrands(category: string): Promise<CategoryBrandsResponse> {
  return get(`/api/category-brands?category=${encodeURIComponent(category)}`)
}

// `view=titles`: uma linha por obra, com as fontes dentro. Servidor antigo
// ignora o parâmetro e devolve uma linha por URL, que o Cinema também entende.
export async function fetchVodSummary(signal?: AbortSignal): Promise<VodSummary> {
  return get('/api/vod/summary?view=titles', signal)
}

/** Fontes atuais de um filme ou episódio, a partir do id de qualquer uma delas. */
export async function fetchVodSources(id: string, signal?: AbortSignal): Promise<{ ok: boolean; items: VodSource[] }> {
  return get(`/api/vod/sources?id=${encodeURIComponent(id)}`, signal)
}

function vodListPath(kind: 'movies' | 'series' | 'recordings', opts: {
  q?: string
  country?: string
  genre?: string
  /** ADD-23: id de uma seção do Cinema; só filmes e séries a entendem. */
  section?: string
  /** `title` = A–Z; sem ele, a ordem padrão do servidor (capa, nota e ano). */
  sort?: 'title'
  limit?: number
  offset?: number
}): string {
  const params = new URLSearchParams()
  if (opts.q) params.set('q', opts.q)
  if (opts.country) params.set('country', opts.country)
  if (opts.genre) params.set('genre', opts.genre)
  if (opts.section) params.set('section', opts.section)
  if (opts.sort) params.set('sort', opts.sort)
  if (opts.limit != null) params.set('limit', String(opts.limit))
  if (opts.offset != null) params.set('offset', String(opts.offset))
  if (kind !== 'recordings') params.set('view', 'titles')
  const query = params.toString()
  return `/api/vod/${kind}${query ? `?${query}` : ''}`
}

export async function fetchVodMovies(
  opts: Parameters<typeof vodListPath>[1] = {},
): Promise<VodListResponse<VodItem>> {
  return get(vodListPath('movies', opts))
}

export async function fetchVodRecordings(
  opts: Parameters<typeof vodListPath>[1] = {},
): Promise<VodListResponse<VodItem>> {
  return get(vodListPath('recordings', opts))
}

export async function fetchVodSeries(
  opts: Parameters<typeof vodListPath>[1] = {},
): Promise<VodListResponse<VodSeries>> {
  return get(vodListPath('series', opts))
}

export async function fetchVodEpisodes(seriesId: string, season?: number): Promise<VodEpisodesResponse> {
  const query = `?${season == null ? '' : `season=${season}&`}view=titles`
  return get(`/api/vod/series/${encodeURIComponent(seriesId)}/episodes${query}`)
}

export async function fetchBackendState(signal?: AbortSignal): Promise<BackendStateResponse> {
  const state = await get<BackendStateResponse>('/api/state', signal)
  if (
    typeof state.api_version !== 'number'
    || state.api_version < 2
    || !state.capabilities?.includes('scoped_job_control')
  ) {
    throw new Error(
      'Backend incompatível: feche a versão antiga que ocupa a porta 8472 e abra o app novamente',
    )
  }
  return state
}

export async function fetchKodiStatus(): Promise<KodiStatusResponse> {
  return get('/api/kodi/status')
}

export interface PublishedPlaylist {
  slug: string
  title: string
  description: string
  section: string
  /** ``null`` quando o arquivo ainda não foi gerado. */
  live_entries?: number
  entries: number | null
  /** ``null`` sem PLAYLIST_TOKEN ou STREAMWORKS_PUBLIC_BASE_URL no backend. */
  url: string | null
}

export interface PlaylistsResponse {
  ok: boolean
  playlists: PublishedPlaylist[]
  links: boolean
}

export async function fetchPlaylists(signal?: AbortSignal): Promise<PlaylistsResponse> {
  return get('/api/playlists', signal)
}

export async function fetchValidationPresets(): Promise<PresetsResponse> {
  return get('/api/presets')
}

export async function fetchOperationsOverview(signal?: AbortSignal): Promise<OperationsOverviewResponse> {
  return get('/api/operations/overview', signal)
}

export async function fetchRunInsights(signal?: AbortSignal): Promise<RunInsights> {
  return get('/api/run-insights', signal)
}

export async function fetchRunHistory(limit = 30, signal?: AbortSignal): Promise<RunHistoryResponse> {
  return get(`/api/run-history?limit=${limit}`, signal)
}

export async function activateRun(runId: string): Promise<ActivateRunResponse> {
  return post('/api/run-history/activate', { run_id: runId })
}

export async function apiPlay(url: string, title: string, live = false): Promise<void> {
  await post('/api/play', { url, title, live })
}

export async function apiStop(): Promise<void> {
  await post('/api/stop')
}

const SERVER_STREAM_PATHS = ['/api/addons/torrent/', '/api/addons/acestream/', REMOTE_STREAM_PATH]

/**
 * ADD-08, ADD-10 e ADD-21: stream que o próprio servidor entrega (torrent ou
 * AceStream pelo motor, ou servidor remoto do usuário). Já vem da origem do
 * backend: não passa pelo proxy nem pela sonda, que abriria o arquivo duas vezes.
 */
export function isServerStream(url: string): boolean {
  return SERVER_STREAM_PATHS.some(path => url.includes(path))
}

/** O servidor devolve só o caminho; quem sabe a origem do backend é o cliente. */
export function serverStreamUrl(url: string | undefined): string | undefined {
  if (!url || !SERVER_STREAM_PATHS.some(path => url.startsWith(path))) return url
  return `${apiBase() || window.location.origin}${url}`
}

// Roteia o stream pelo handler nativo iptv:// registrado no processo principal.
// Usa net.fetch do Electron: segue redirects, HTTP/2, sem restrições CORS/CSP.
// No navegador o equivalente é o /hls-proxy do backend Python (mesma origem).
export function proxyUrl(url: string, context?: string): string {
  if (isServerStream(url)) return url
  if (isElectron()) return `iptv://stream?url=${encodeURIComponent(url)}${context ? `&context=${encodeURIComponent(context)}` : ''}`
  return `${apiBase()}/hls-proxy?url=${encodeURIComponent(url)}`
}

// Alguns HLS live vêm com MPEG-TS + áudio MP2, combinação que o hls.js/MSE não
// estabiliza no Chromium. O main process concatena segmentos TS e entrega para
// mpegts.js como stream contínuo. Sem Electron não há relay HLS→TS: o fallback
// vai direto para o transcode do backend.
export function hlsTsProxyUrl(url: string, context?: string): string {
  if (isElectron()) return `iptv://stream?mode=hls-ts&url=${encodeURIComponent(url)}${context ? `&context=${encodeURIComponent(context)}` : ''}`
  return hlsTranscodeProxyUrl(url)
}

// Último fallback para HLS com áudio fora do suporte do Chromium/MSE (ex.: MP2):
// ffmpeg copia o vídeo e transcodifica só o áudio para AAC em MP4 fragmentado.
// `vod` pede playlist completa (EVENT) em vez da janela deslizante do ao vivo.
export function hlsTranscodeProxyUrl(url: string, vod = false, context?: string): string {
  if (isElectron()) return `iptv://stream?mode=hls-transcode&url=${encodeURIComponent(url)}${context ? `&context=${encodeURIComponent(context)}` : ''}`
  return `${apiBase()}/stream-transcode?url=${encodeURIComponent(url)}${vod ? '&vod=1' : ''}${canPlayHevc() ? '&hevc=1' : ''}`
}

const HEVC_MP4 = 'video/mp4; codecs="hvc1.1.6.L120.B0"'
let hevcSupport: boolean | undefined

/**
 * O navegador decodifica HEVC em fMP4? Com `hevc=1` o servidor copia origem
 * HEVC em vez de recodificar para H.264, que no host de publicação roda abaixo
 * do tempo real. iPhone e iPad tocam pelo player nativo; os demais pelo
 * hls.js, que depende do MediaSource.
 */
export function canPlayHevc(): boolean {
  if (hevcSupport !== undefined) return hevcSupport
  if (isElectron() || typeof document === 'undefined') return false
  const native = document.createElement('video').canPlayType(HEVC_MP4) === 'probably'
  const mse = typeof MediaSource !== 'undefined' && MediaSource.isTypeSupported?.(HEVC_MP4) === true
  hevcSupport = isAppleMobile() ? native : native && mse
  return hevcSupport
}

/** Só para testes: esquece a detecção de HEVC. */
export function resetHevcSupport(): void {
  hevcSupport = undefined
}

// Probe da origem para o modo web — mesmo contrato do stream:probe do Electron.
export async function apiProbe(url: string): Promise<import('@/types').StreamProbeResult> {
  const res = await fetch(`${apiBase()}/api/probe?url=${encodeURIComponent(url)}`, {
    headers: controlHeaders(),
    credentials: 'include',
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
  kind?: 'validate' | 'pipeline' | string;
  command?: string;
  job_id?: string;
  cancelled?: boolean;
  log: string[];
  exitcode?: number;
}

export async function fetchPlaylistStatus(): Promise<PlaylistStatusResponse> {
  return get('/api/playlist-status')
}

export async function fetchRemoteStatus(): Promise<RemoteStatusResponse> {
  return get('/api/remote-status')
}

export async function startValidate(preset = 'fast'): Promise<{ ok: boolean; message?: string; job_id?: string }> {
  return post('/api/validate', { preset })
}

export async function fetchValidateStatus(): Promise<ValidateStatusResponse> {
  return get('/api/validate/status')
}

export async function cancelJob(jobId: string): Promise<{ ok: boolean; message?: string }> {
  return post('/api/cancel', { job_id: jobId })
}

// ── Pipeline steps ─────────────────────────────────────────────────────────

export interface PipelineJobResponse {
  ok: boolean;
  message?: string;
  job_id?: string;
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

/** Valida os filmes e séries que o `update` separou e publica o Cinema. */
export async function apiValidateVod(): Promise<PipelineJobResponse> {
  return post('/api/validate-vod')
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
  details?: Record<string, unknown>;
}

export async function apiKodiSetup(opts: {
  playlist_url?: string;
  remote?: boolean;
  control_room_url?: string;
  epg_url?: string;
} = {}): Promise<KodiActionResponse> {
  return post('/api/kodi/setup', opts)
}

// A origem dos addons vem só de STREAMWORKS_KODI_BUILD_ROOT no servidor; a API
// recusa caminho local enviado pelo cliente.
export async function apiKodiInstallAddon(): Promise<KodiActionResponse> {
  return post('/api/kodi/install-addon', {})
}

export async function apiKodiInstallInputstreams(): Promise<KodiActionResponse> {
  return post('/api/kodi/install-inputstreams', {})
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
  logos_declared?: number;
  logos_accessible?: number;
  logo_candidates_accessible?: number;
  vault_resting?: number;
  vault_rescued?: number;
}

export interface StatsHistoryPoint {
  date: string;
  generated_at?: string;
  run_id?: string;
  success_rate: number;
  valid: number;
  total: number;
  merged: number;
  sources_failed?: number;
  logo_coverage_pct?: number;
  health_status?: string;
  quality_score?: number;
}

export interface StatsPerformance {
  status?: 'healthy' | 'degraded' | 'critical' | 'warming_up';
  quality_score?: number;
  alerts?: Array<{ level: string; code: string; message: string }>;
  baseline?: {
    runs?: number;
    valid_median?: number;
    success_rate_median?: number;
    /** Escopo do histórico usado na comparação (exact, compatible_kind...). */
    scope?: string;
    /** `config_changed`: as fontes mudaram e a baseline nova está em formação. */
    reason?: string;
    /** Runs da configuração atual, incluindo o próprio run. */
    current_config_runs?: number | null;
    /** Runs que a configuração precisa para virar escopo próprio. */
    config_min_runs?: number;
  };
  current?: { valid?: number; checked?: number; success_rate?: number };
  vs_baseline?: { valid_delta_pct?: number | null; success_rate_delta_pp?: number | null };
  vs_previous?: { valid_delta_pct?: number | null; success_rate_delta_pp?: number | null };
  logos?: { accessible?: number; total?: number; coverage_pct?: number };
}

export interface SourceRegression {
  source: string;
  valid: number;
  total: number;
  valid_delta: number;
  rate_delta_pp?: number | null;
  contribution_pct?: number;
}

export interface StatsSourceHealth {
  configured_active?: number;
  discovered?: number;
  fetch_total?: number;
  fetch_ok?: number;
  fetch_failed?: number;
  fetch_success_pct?: number;
  sources_with_normalized_entries?: number;
  zero_valid?: number;
  top_source_concentration_pct?: number;
  regressions?: SourceRegression[];
}

export interface StatsStageTiming {
  status?: 'completed' | 'failed';
  started_at?: string;
  finished_at?: string;
  duration_seconds?: number;
  items?: number;
  items_per_second?: number | null;
}

export interface StatsResponse {
  ok: boolean;
  generated: boolean;
  stats: {
    today?: string;
    metrics?: StatsMetrics;
    history?: StatsHistoryPoint[];
    performance?: StatsPerformance;
    source_health?: StatsSourceHealth;
    stage_durations_seconds?: Record<string, number>;
    stage_timings?: Record<string, StatsStageTiming>;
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

export type ApplyTime = 'immediate' | 'next_run' | 'restart'

export interface SecretInfo {
  key: string
  label: string
  help: string
  defined: boolean
  source: 'ui' | 'env' | ''
  updated_at: string
  revocable: boolean
  apply: ApplyTime
}

export async function getSecrets(): Promise<SecretInfo[]> {
  const res = await fetch(`${apiBase()}/api/secrets`, { headers: controlHeaders(), credentials: 'include' })
  if (res.status === 404) return []
  return (await decodeResponse<{ secrets: SecretInfo[] }>(res)).secrets
}

export function changeSecret(payload: { action: 'set'; key: string; value: string } | { action: 'revoke'; key: string }) {
  return post<{ ok: true; secret: SecretInfo } | { ok: false; error: string }>('/api/secrets', payload)
}

export interface AuditChange {
  id?: string
  key?: string
  at: string
  actor: string
  action: string
  before: unknown
  after: unknown
}

export type AuditKind = ConfigItemKind | 'runtime-settings' | 'secrets'

export function getAudit(kind: AuditKind) {
  return get<{ changes: AuditChange[] }>(`/api/config-items?kind=${kind}&audit=1`)
}

export interface RuntimeSetting {
  default?: string | number | boolean | null
  placeholder?: string
  consumers?: string[]
  apply?: ApplyTime
  key: string
  group: string
  label: string
  help: string
  kind: 'int' | 'float' | 'bool' | 'choice'
  minimum: number | null
  maximum: number | null
  choices: string[]
}

export interface RuntimeSettingsResponse {
  origins?: Record<string, string>
  version?: string | number
  run_version?: string | number | null
  updated_at?: string
  ok: boolean
  settings: RuntimeSetting[]
  /** Ajustes salvos pela UI; vencem o .env no próximo run. */
  values: Record<string, string>
  /** Valor herdado do .env do compose, quando existe. */
  base: Record<string, string>
}

export async function getRuntimeSettings(): Promise<RuntimeSettingsResponse> {
  return get('/api/runtime-settings')
}

export async function saveRuntimeSettings(env: Record<string, string>): Promise<{ ok: boolean; env?: Record<string, string>; error?: string }> {
  return post('/api/runtime-settings', { env })
}

// ── Itens de configuração (fontes, hosts bloqueados e filtros) ───────────────

export type ConfigItemKind = 'logo_aliases' | 'vod_sources' | 'epgs' | 'discovery_seeds' | 'sources' | 'blocked_hosts' | 'filters'

export interface ConfigItemStats {
  valid?: number | null
  invalid?: number | null
  tested?: number | null
  success_rate?: number | null
  score?: number | null
  fetch_status?: string | null
  lines?: number | null
}

/** Tipo medido no último merge; `unknown` quando não há medição válida. */
export type SourceType = 'stream' | 'mixed' | 'vod' | 'unknown'

export interface ConfigItem {
  type?: SourceType
  linear?: number
  vod?: number
  measured_at?: string
  country?: string
  slug?: string
  mode?: string
  mirror?: string
  id: string
  line: number
  state: string
  reason: string
  /** Data (AAAA-MM-DD) citada na nota do estado, quando existe. */
  state_date: string
  /** Estado gravado pela automação (quarentena ou bloqueio automático). */
  auto: boolean
  /** Última mudança feita pela UI, em ISO 8601. */
  updated_at: string
  updated_by: string
  stats?: ConfigItemStats
  name?: string
  url?: string
  group?: string
  notes?: string
  host?: string
  note?: string
  expires?: string
  streams?: string
  pattern?: string
}

export interface ConfigItemsResponse {
  revision?: string
  ok: boolean
  kind: ConfigItemKind
  file: string
  states: string[]
  counts: Record<string, number>
  total: number
  modified_at: string
  items: ConfigItem[]
  error?: string
}

export interface ConfigItemAction {
  revision?: string
  /** `restore` desfaz a última exclusão ou edição do `id`: quem sabe a credencial é o servidor. */
  action: 'add' | 'update' | 'state' | 'delete' | 'restore'
  /** Em `restore`: a alteração a desfazer, como o servidor a devolveu. */
  op?: string
  id?: string
  state?: string
  reason?: string
  fields?: Record<string, string>
}

export interface ConfigItemResult {
  revision?: string
  ok: boolean
  /** O que o servidor fez; `restore` volta como `add` ou `update`. */
  action?: string
  /** Identifica esta alteração no histórico, para o "Desfazer". */
  op?: string
  id?: string
  item?: ConfigItem | null
  error?: string
}

export async function getConfigItems(kind: ConfigItemKind): Promise<ConfigItemsResponse> {
  return get(`/api/config-items?kind=${kind}`)
}

export async function applyConfigItem(kind: ConfigItemKind, action: ConfigItemAction): Promise<ConfigItemResult> {
  return post('/api/config-items', { kind, ...action })
}

export interface ConfigSyncStatus {
  ok: boolean
  /** O servidor só publica: os jobs rodam em outra máquina. */
  enabled: boolean
  pending: number
  rejected: { at: string; kind: string; id: string; error: string }[]
}

export async function getConfigSync(): Promise<ConfigSyncStatus> {
  return get('/api/config-sync')
}

export async function saveConfig(
  name: ConfigName,
  content: unknown,
): Promise<{ ok: boolean; name?: string; bytes?: number; error?: string }> {
  return post('/api/config/save', { name, content })
}

// ── Addons (ADD-02/ADD-03) ─────────────────────────────────────────────────
// O servidor guarda a URL de cada addon e nunca a devolve: aqui só chegam
// nome, estado e o que o addon entrega.

export interface AddonRecord {
  id: string
  name: string
  description: string
  version: string
  logo: string
  types: string[]
  resources: string[]
  catalogs: number
  adult: boolean
  p2p: boolean
  configurable: boolean
  position: number
  enabled: boolean
  adult_allowed: boolean
  health: 'ok' | 'degraded' | 'paused'
  failures: number
  last_error_message: string
}

export interface AddonCatalogRow {
  addon: string
  addon_name: string
  type: string
  id: string
  name: string
  search: boolean
  search_only: boolean
  genres: string[]
  paged: boolean
  /**
   * ADD-23: estante da fileira. `movie`, `series` ou `live`, ou o id de uma
   * seção do Cinema (`anime`, `dorama`…). Servidor antigo não manda.
   */
  section?: string
}

export interface AddonItem {
  id: string
  type: string
  name: string
  poster: string
  poster_shape: 'poster' | 'landscape' | 'square'
  background: string
  release_info: string
  genres: string[]
  description: string
  imdb_rating: string
  runtime: string
  addon?: string
  /**
   * `own`: o catálogo do servidor tem o título. `none`: não tem, e nenhum addon
   * ligado entrega streams dele. Ausente: só abrindo a ficha se sabe.
   */
  source?: 'own' | 'none'
}

/**
 * ADD-24: addon que passou do prazo ou falhou, e as fileiras que faltaram por
 * isso. `pending`: o servidor segue buscando, e a próxima leitura pode já trazer.
 * Servidor antigo não manda a lista.
 */
export interface AddonMiss {
  addon: string
  addon_name: string
  status: string
  /** Motivo curto, pronto para a tela: "demorou a responder". */
  reason: string
  pending: boolean
  catalogs: { type: string; id: string; name: string; section?: string }[]
}

/** Fileira de uma busca nos addons, já com o que ela achou. */
export type AddonSearchRow = Pick<AddonCatalogRow, 'addon' | 'addon_name' | 'type' | 'id' | 'name' | 'section'> & { items: AddonItem[] }

export interface AddonVideo {
  id: string
  title: string
  season: number | null
  episode: number | null
  released: string
  thumbnail: string
}

export interface AddonMeta extends AddonItem {
  videos: AddonVideo[]
}

export interface AddonSubtitle {
  url: string
  lang: string
  label: string
  /** Caminho do proxy que entrega a legenda em WebVTT. */
  track: string
  addon?: string
}

export interface AddonStream {
  kind: 'url' | 'infoHash' | 'externalUrl' | 'ytId' | 'acestream' | 'nzb'
  name: string
  title: string
  headers: Record<string, string>
  not_web_ready: boolean
  quality: '4K' | 'FHD' | 'HD' | 'SD' | ''
  audio: 'dual' | 'dub' | 'leg' | ''
  web_ready?: boolean
  subtitles: AddonSubtitle[]
  filename: string
  size: number | null
  url?: string
  external_url?: string
  yt_id?: string
  addon: string
  addon_name: string
  playable: boolean
  reason: string
  /** `behaviorHints.bingeGroup`: streams do mesmo release entre episódios. */
  binge_group?: string
  /** ADD-18: chaves ClearKey do fluxo DASH (`KID -> chave`, hexadecimal). */
  clear_keys?: Record<string, string>
  /** ADD-08: torrent tocado pelo motor do servidor, e o aviso que o acompanha. */
  p2p?: boolean
  notice?: string
  /** ADD-09: o link vence (portal Stalker): peça os streams de novo ao tocar. */
  expires?: boolean
  /** Torrent (`kind: infoHash`): o que `resolveDebrid` precisa. */
  info_hash?: string
  file_idx?: number | null
  /**
   * ADD-07: uma conta debrid pode entregar este torrent. `cached: null` quer
   * dizer que o serviço não informa: só pedindo o link para saber.
   */
  debrid?: { service: string; name: string; cached: true | null }
  /** ADD-21: o que `resolveStream` manda para NZB e para AceStream. */
  nzb_id?: string
  ace_id?: string
  /** Quem entrega o NZB ou o AceStream; ausente, a fonte não toca (`reason`). */
  resolver?: { service: string; name: string; cached: true | null }
}

/** ADD-07: conta debrid; a chave se define e revoga em `changeSecret(secret)`. */
export interface DebridService {
  id: string
  name: string
  secret: string
  defined: boolean
  /** O serviço informa o que está em cache; sem isso não há selo. */
  cache_check: boolean
  /** ADD-21: a conta também resolve NZB. */
  usenet?: boolean
}

export async function fetchDebridServices(signal?: AbortSignal): Promise<{ ok: boolean; services: DebridService[] }> {
  return get('/api/addons/debrid', signal)
}

/** Confere a chave e a assinatura. `expires_at`: época em segundos, ou 0. */
export async function testDebridKey(service: string): Promise<{ ok: boolean; name: string; expires_at: number }> {
  return post('/api/addons/debrid/test', { service })
}

/** Link HTTPS do torrent pela conta debrid; abortar `signal` cancela no servidor. */
export async function resolveDebrid(stream: DebridStream, signal: AbortSignal): Promise<{ url: string; name: string }> {
  const { info_hash, file_idx, filename } = stream
  return post('/api/addons/resolve', { info_hash, file_idx, filename }, signal)
}

/** ADD-21: motor AceStream do usuário. O endereço só sobe, em `changeSecret(secret)`. */
export interface AcestreamEngine {
  ok: boolean
  secret: string
  defined: boolean
  sessions: number
  limit: number
  notice: string
}

export async function fetchAcestreamEngine(signal?: AbortSignal): Promise<AcestreamEngine> {
  return get('/api/addons/acestream', signal)
}

/** Pergunta a versão ao motor; não abre transmissão. */
export async function testAcestreamEngine(): Promise<{ ok: boolean; version: string }> {
  return post('/api/addons/acestream/test', {})
}

let releasing: Promise<unknown> = Promise.resolve()

/**
 * Encerra no motor a transmissão que tocava. `leaving`: a página está fechando,
 * e o beacon é o envio feito para isso. Ele não leva o token do Electron, que
 * continua no `fetch`. Se nem ele chegar, a sessão vence por prazo no servidor.
 */
export function releaseAcestream(url: string, leaving = false): void {
  const path = `${apiBase()}/api/addons/acestream/stop`
  const body = new Blob([JSON.stringify({ url })], { type: 'application/json' })
  if (leaving && !isElectron() && navigator.sendBeacon?.(path, body)) return
  releasing = fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...controlHeaders() },
    credentials: 'include',
    body: JSON.stringify({ url }),
    keepalive: true,
  }).catch(() => { /* a sessão esquecida vence por prazo no servidor */ })
}

/** Endereço do NZB ou do AceStream; abortar `signal` cancela no servidor. */
export async function resolveStream(stream: ResolverStream, signal: AbortSignal): Promise<{ url: string; name: string }> {
  // Reabrir a fonte encerra a sessão anterior, que ainda ocuparia uma vaga.
  await releasing
  const { kind, id, filename } = stream
  const found = await post<{ url: string; name: string }>('/api/addons/resolve', { kind, id, filename }, signal)
  return { ...found, url: serverStreamUrl(found.url)! }
}

export interface AddonReport {
  id: string
  name: string
  status: string
  message: string
  count: number
}

/** `configure_url`: o addon precisa ser configurado antes (`configurationRequired`). */
type AddonResult = { ok: boolean; addon?: AddonRecord; error?: string; configure_url?: string }

/** ADD-09: addon que é uma lista do usuário (M3U, conta Xtream, portal Stalker ou lista do Saimo). */
export interface AddonListInfo {
  kind: 'm3u' | 'xtream' | 'file' | 'saimo' | 'fast' | 'stalker'
  live: number
  movies: number
  series: number
  refreshed_at: number
  error: string
  /** A lista tem guia XMLTV (o endereço leva credencial e não sai do servidor). */
  guide?: boolean
  /** Canais com catch-up (programas anteriores) da conta Xtream. */
  catchup?: number
}

export type AddonListInput =
  | { kind: 'm3u'; name: string; url: string; guide?: string }
  /** ADD-15: endereço do Saimo (canais ou filmes); o servidor converte o formato. */
  | { kind: 'saimo'; name: string; url: string }
  /** ADD-20: canais FAST direto da origem; não há URL do usuário. */
  | { kind: 'fast'; name: string; provider: 'pluto' }
  | { kind: 'xtream'; name: string; server: string; username: string; password: string }
  /** Portal Stalker/MAG, experimental: o addon entra desabilitado. */
  | { kind: 'stalker'; name: string; portal: string; mac: string }
  | { kind: 'file'; name: string; file: File; guide?: string }

export async function fetchAddons(signal?: AbortSignal): Promise<{
  ok: boolean
  addons: AddonRecord[]
  limits: { addons: number }
  lists?: Record<string, AddonListInfo>
  servers?: Record<string, RemoteServerInfo>
}> {
  return get('/api/addons', signal)
}

/** ADD-10: addon que é um servidor do usuário. O endereço e o segredo não voltam. */
export interface RemoteServerInfo {
  kind: 'jellyfin' | 'plex' | 'webdav'
  user: string
  /** Há credencial guardada? O valor nunca sai do servidor. */
  credential: boolean
  api_key: boolean
  /** O servidor de origem guarda a posição do filme. */
  progress: boolean
  /** Pasta WebDAV maior que o limite de leitura: só uma parte entrou. */
  partial: boolean
  error: string
}

export type RemoteCredential =
  | { username: string; password: string }
  | { api_key: string; username?: string }
  | { token: string }
  /** Plex: o login por código (`flow`) e o servidor escolhido na conta. */
  | { flow: string; server: string }

export type RemoteServerInput = { kind: RemoteServerInfo['kind']; name: string; url?: string } & RemoteCredential

export interface RemoteServerCheck {
  ok: boolean
  server: { product: string; version: string; libraries: string[] }
}

export async function addRemoteServer(input: RemoteServerInput): Promise<AddonResult> {
  return post('/api/addons/servers', input)
}

/** Confere um servidor já guardado (`id`) ou o que ainda está no formulário. */
export async function testRemoteServer(input: { id: string } | RemoteServerInput): Promise<RemoteServerCheck> {
  return post('/api/addons/servers/test', input)
}

/** Troca a credencial de um servidor guardado, no mesmo endereço. */
export async function loginRemoteServer(id: string, credential: RemoteCredential): Promise<AddonResult> {
  return post('/api/addons/servers/login', { id, ...credential })
}

export interface PlexLogin {
  flow: string
  code: string
  link: string
  expires_in: number
  poll_seconds: number
}

export interface PlexLoginStatus {
  status: 'waiting' | 'authorized' | 'expired'
  servers: { id: string; name: string; owned: boolean }[]
}

export async function startPlexLogin(): Promise<PlexLogin> {
  return post('/api/addons/servers/plex/start', {})
}

export async function fetchPlexLogin(flow: string): Promise<PlexLoginStatus> {
  return post('/api/addons/servers/plex/status', { flow })
}

export async function cancelPlexLogin(flow: string): Promise<void> {
  await post('/api/addons/servers/plex/cancel', { flow })
}

export interface RemoteProgress {
  /** O endereço que está tocando: o bilhete diz o título e a sessão. */
  stream: string
  event: 'start' | 'progress' | 'pause' | 'stop'
  position: number
  duration: number
}

/** `keepalive`: o pedido termina mesmo com a página fechando. */
export async function reportRemoteProgress(report: RemoteProgress, keepalive = false): Promise<boolean> {
  try {
    const res = await fetch(`${apiBase()}/api/addons/progress`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...controlHeaders() },
      credentials: 'include',
      body: JSON.stringify(report),
      keepalive,
    })
    return res.ok
  } catch {
    // Servidor de origem ou rede fora do ar: a reprodução não para por isso.
    return false
  }
}

/** O servidor baixa a lista antes de responder: pode levar um minuto. */
export async function createAddonList(input: AddonListInput): Promise<AddonResult> {
  if (input.kind === 'file') return uploadAddonList(input)
  return post('/api/addons/lists', input)
}

/** Lista enviada como arquivo: o corpo é o próprio arquivo, sem JSON. */
export async function uploadAddonList(input: { name: string; file: Blob; guide?: string }): Promise<AddonResult> {
  const params = new URLSearchParams({ name: input.name })
  if (input.guide) params.set('guide', input.guide)
  const res = await fetch(`${apiBase()}/api/addons/lists/upload?${params}`, {
    method: 'POST',
    headers: { 'Content-Type': 'audio/x-mpegurl', ...controlHeaders() },
    credentials: 'include',
    body: input.file,
  })
  return decodeResponse<AddonResult>(res)
}

export async function installAddon(url: string): Promise<AddonResult> {
  return post('/api/addons', { url })
}

export async function updateAddon(
  id: string,
  changes: { enabled?: boolean; adult_allowed?: boolean; position?: number },
): Promise<AddonResult> {
  return post('/api/addons/update', { id, ...changes })
}

export async function removeAddon(id: string): Promise<{ ok: boolean; error?: string }> {
  return post('/api/addons/remove', { id })
}

export async function refreshAddon(id: string): Promise<AddonResult> {
  return post('/api/addons/refresh', { id })
}

/** ADD-05: em que pé está a instalação por código na TV. */
export type AddonPairStatus = 'waiting' | 'received' | 'installed' | 'failed' | 'cancelled' | 'expired'

export interface AddonPairAddon {
  id: string
  name: string
  version: string
  description: string
  logo: string
}

export type AddonPairSent =
  | { ok: true; status: 'received'; receipt: string; expires_in: number; poll_seconds: number; addon: AddonPairAddon }
  | { ok: false; error: string; configure_url?: string }

/** Envia a URL de um addon à TV que mostra `code`; quem instala é a TV. */
export async function sendAddonToTv(code: string, url: string): Promise<AddonPairSent> {
  return post('/api/addons/pair/send', { code, url })
}

/** O que a TV fez com o addon enviado, pelo recibo do envio. */
export async function fetchAddonPairStatus(receipt: string): Promise<{
  ok: boolean
  status: AddonPairStatus
  expires_in: number
  addon: AddonPairAddon | null
  error: string
}> {
  return post('/api/addons/pair/status', { receipt })
}

/** Página de configuração de um addon instalado (abre no navegador). */
export async function configureAddon(id: string): Promise<{ ok: boolean; configure_url?: string; error?: string }> {
  return post('/api/addons/configure', { id })
}

export async function fetchAddonCatalogs(signal?: AbortSignal): Promise<{ ok: boolean; catalogs: AddonCatalogRow[]; sections?: AddonSection[]; unanswered?: AddonMiss[] }> {
  return get('/api/addons/catalogs', signal)
}

function addonPath(...parts: string[]): string {
  return `/api/addons/${parts.map(encodeURIComponent).join('/')}`
}

export async function fetchAddonCatalog(
  row: Pick<AddonCatalogRow, 'addon' | 'type' | 'id'>,
  opts: { skip?: number; genre?: string; search?: string } = {},
  signal?: AbortSignal,
): Promise<{ ok: boolean; items: AddonItem[]; has_more?: boolean; next_skip?: number; error?: string; unanswered?: AddonMiss[] }> {
  const params = new URLSearchParams(REMOTE_CLIENT)
  if (opts.skip) params.set('skip', String(opts.skip))
  if (opts.genre) params.set('genre', opts.genre)
  if (opts.search) params.set('q', opts.search)
  return get(`${addonPath('catalog', row.addon, row.type, row.id)}?${params}`, signal)
}

export async function searchAddons(
  text: string,
  signal?: AbortSignal,
): Promise<{ ok: boolean; rows: AddonSearchRow[]; unanswered?: AddonMiss[] }> {
  return get(`/api/addons/search?q=${encodeURIComponent(text)}&${REMOTE_CLIENT}`, signal)
}

export async function fetchAddonMeta(type: string, id: string, signal?: AbortSignal): Promise<{ ok: boolean; meta: AddonMeta | null }> {
  return get(`${addonPath('meta', type, id)}?${REMOTE_CLIENT}`, signal)
}

function alternates(ids: string[]): string {
  const params = new URLSearchParams()
  for (const id of ids) params.append('alt', id)
  const query = params.toString()
  return query ? `?${query}` : ''
}

/** `alt`: outros ids do mesmo título (`tmdb:603`), para addons que não usam o primeiro. */
export async function fetchAddonStreams(
  type: string,
  id: string,
  signal?: AbortSignal,
  alt: string[] = [],
  prefer: { audio?: string; binge?: string } = {},
): Promise<{ ok: boolean; streams: AddonStream[]; addons: AddonReport[]; hidden_adult?: number }> {
  const params = new URLSearchParams(alternates(alt).slice(1))
  params.set('remote', '1')
  if (prefer.audio) params.set('audio', prefer.audio)
  if (prefer.binge) params.set('binge', prefer.binge)
  const found = await get<{ ok: boolean; streams: AddonStream[]; addons: AddonReport[]; hidden_adult?: number }>(
    `${addonPath('streams', type, id)}?${params}`, signal,
  )
  return { ...found, streams: (found.streams ?? []).map(stream => ({ ...stream, url: serverStreamUrl(stream.url) })) }
}

export async function fetchAddonSubtitles(
  type: string,
  id: string,
  signal?: AbortSignal,
  alt: string[] = [],
): Promise<{ ok: boolean; subtitles: AddonSubtitle[] }> {
  return get(`${addonPath('subtitles', type, id)}${alternates(alt)}`, signal)
}
