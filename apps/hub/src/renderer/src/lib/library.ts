import { workspace as normalize } from './workspace'
import type { PreferencesDocument } from '@/api/client'
import type { Channel, ChannelGroup } from '@/types'

// Biblioteca pessoal do Hub: favoritos, recentes e progresso de VOD.
//
// Favoritos v1 guardavam a variante (id = hash da URL): quando o pipeline
// trocava a fonte, o favorito apontava para uma URL morta, e favoritar outra
// fonte do mesmo canal criava um segundo favorito. A v2 guarda a chave do
// grupo (estável entre runs) e uma cópia da primária só para exibir/tocar
// enquanto o backend não resolve os dados atuais.

export const LIBRARY_KEY = 'iptv_library_v2'
const LEGACY_FAVORITES_KEY = 'iptv_favorites_v1'
const LEGACY_HISTORY_KEY = 'iptv_history_v1'

export const MAX_FAVORITES = 500
export const MAX_HISTORY = 20
export const MAX_VOD_PROGRESS = 200
/** Abaixo disso não vale "continuar"; acima, o título conta como assistido. */
export const VOD_RESUME_MIN_SECONDS = 30
export const VOD_FINISHED_RATIO = 0.95

export interface FavoriteEntry {
  /** Chave do grupo; favoritos migrados da v1 usam o id da variante. */
  key: string
  channel: Channel
  addedAt: number
}

export interface VodProgress {
  channel: Channel
  position: number
  duration: number
  updatedAt: number
}

export interface LibraryState {
  workspace?: import('./workspace').Workspace
  updatedAt: number
  favorites: FavoriteEntry[]
  history: Channel[]
  vodProgress: Record<string, VodProgress>
}

export const EMPTY_LIBRARY: LibraryState = { updatedAt: 0, favorites: [], history: [], vodProgress: {} }

function readJson(key: string): unknown {
  try {
    const raw = localStorage.getItem(key)
    return raw == null ? null : JSON.parse(raw)
  } catch {
    return null
  }
}

function isChannel(value: unknown): value is Channel {
  return Boolean(value) && typeof value === 'object'
    && typeof (value as Channel).id === 'string' && Boolean((value as Channel).id)
}

/** O app Android até a 1.26 salvava o filme como `vod:vod_…`; o catálogo o conhece por `vod_…`. */
function catalogId(id: string): string {
  return id.startsWith('vod:vod_') ? id.slice('vod:'.length) : id
}

const CHANNEL_TEXT_FIELDS = ['title', 'url', 'logo', 'group', 'source', 'tvg_id'] as const

/**
 * Completa os campos de texto que o tipo `Channel` promete.
 *
 * O documento de `/api/preferences` também é escrito pelo app Android, que
 * omite campo vazio (canal sem logo chega sem `logo`). Um `undefined` ali
 * derrubava a interface inteira no primeiro `.trim()`, e a PWA abria em
 * branco para todos os aparelhos que compartilham o documento.
 */
function completeChannel(channel: Channel): Channel {
  const fixed: Channel = { ...channel }
  for (const field of CHANNEL_TEXT_FIELDS) {
    if (typeof fixed[field] !== 'string') fixed[field] = ''
  }
  // O Android também omite a qualidade quando ela é a padrão dele.
  if (typeof fixed.quality !== 'string') fixed.quality = 'SD'
  for (const field of ['logo_candidates', 'source_ids'] as const) {
    if (!Array.isArray(fixed[field])) delete fixed[field]
    else fixed[field] = fixed[field].filter(item => typeof item === 'string')
  }
  fixed.id = catalogId(fixed.id)
  // Sem o tipo, o player trata o filme como canal ao vivo e não o retoma.
  if (fixed.id.startsWith('vod_') && !fixed.catalog?.kind) fixed.catalog = { ...fixed.catalog, kind: 'movie' }
  return fixed
}

/** O mesmo filme gravado com e sem o prefixo do Android vira uma entrada: fica a primeira. */
function uniqueBy<T>(items: T[], idOf: (item: T) => string): T[] {
  const seen = new Set<string>()
  return items.filter(item => !seen.has(idOf(item)) && seen.add(idOf(item)))
}

function sanitize(raw: Partial<LibraryState> | null | undefined): LibraryState {
  const favorites = Array.isArray(raw?.favorites)
    ? raw.favorites
      .filter(entry => entry && typeof entry.key === 'string' && entry.key && isChannel(entry.channel))
      .map(entry => ({ ...entry, key: catalogId(entry.key), channel: completeChannel(entry.channel) }))
    : []
  const history = Array.isArray(raw?.history) ? raw.history.filter(isChannel).map(completeChannel) : []
  const vodProgress: Record<string, VodProgress> = {}
  if (raw?.vodProgress && typeof raw.vodProgress === 'object') {
    for (const [savedId, entry] of Object.entries(raw.vodProgress)) {
      if (entry && isChannel(entry.channel) && Number.isFinite(entry.position) && Number.isFinite(entry.duration)) {
        const id = catalogId(savedId)
        // O mesmo filme com e sem o prefixo: fica o ponto mais recente.
        if ((vodProgress[id]?.updatedAt ?? 0) > (entry.updatedAt ?? 0)) continue
        vodProgress[id] = { ...entry, channel: completeChannel(entry.channel) }
      }
    }
  }
  return {
    ...(raw?.workspace ? { workspace: normalize(raw.workspace) } : {}),
    updatedAt: Number.isFinite(raw?.updatedAt) ? Number(raw?.updatedAt) : 0,
    favorites: uniqueBy(favorites, entry => entry.key).slice(0, MAX_FAVORITES),
    history: uniqueBy(history, channel => channel.id).slice(0, MAX_HISTORY),
    vodProgress,
  }
}

/** Lê a v2; sem ela, migra favoritos/recentes da v1 (que continuam no disco). */
export function loadLibrary(now = Date.now()): LibraryState {
  const stored = readJson(LIBRARY_KEY)
  if (stored && typeof stored === 'object') return sanitize(stored as Partial<LibraryState>)
  const legacyFavorites = readJson(LEGACY_FAVORITES_KEY)
  const legacyHistory = readJson(LEGACY_HISTORY_KEY)
  const favorites = (Array.isArray(legacyFavorites) ? legacyFavorites : [])
    .filter(isChannel)
    .map(channel => ({ key: channel.id, channel, addedAt: 0 }))
  const history = (Array.isArray(legacyHistory) ? legacyHistory : []).filter(isChannel)
  const migrated = { updatedAt: 0, favorites, history, vodProgress: {} }
  // Com dados migrados, o carimbo atual faz este aparelho publicar o que tinha.
  return sanitize({ ...migrated, updatedAt: favorites.length || history.length ? now : 0 })
}

export function saveLibrary(state: LibraryState): void {
  try {
    localStorage.setItem(LIBRARY_KEY, JSON.stringify(state))
  } catch {
    /* cota cheia ou modo privado: a sessão segue com o estado em memória */
  }
}

export function toDocument(state: LibraryState): PreferencesDocument {
  return {
    workspace: state.workspace,
    updated_at: state.updatedAt,
    favorites: state.favorites,
    history: state.history,
    vod_progress: state.vodProgress,
  }
}

export function fromDocument(document: PreferencesDocument): LibraryState {
  return sanitize({
    workspace: document.workspace,
    updatedAt: document.updated_at,
    favorites: document.favorites as FavoriteEntry[],
    history: document.history as Channel[],
    vodProgress: document.vod_progress as Record<string, VodProgress>,
  })
}

export function favoriteKeys(state: LibraryState): Set<string> {
  return new Set(state.favorites.map(entry => entry.key))
}

export function groupIsFavorite(keys: Set<string>, group: Pick<ChannelGroup, 'key' | 'variants'>): boolean {
  return keys.has(group.key) || group.variants.some(variant => keys.has(variant.id))
}

export function toggleFavorite(state: LibraryState, group: ChannelGroup, now = Date.now()): LibraryState {
  const ids = new Set([group.key, ...group.variants.map(variant => variant.id)])
  const remaining = state.favorites.filter(entry => !ids.has(entry.key))
  const favorites = remaining.length !== state.favorites.length
    ? remaining
    : [{ key: group.key, channel: group.primary, addedAt: now }, ...state.favorites].slice(0, MAX_FAVORITES)
  return { ...state, favorites, updatedAt: now }
}

/** Importa uma exportação (v2 ou lista de canais da v1), sem duplicar chaves. */
export function importFavorites(state: LibraryState, items: unknown[], now = Date.now()): { state: LibraryState; imported: number } {
  const byKey = new Map(state.favorites.map(entry => [entry.key, entry]))
  let imported = 0
  for (const item of items) {
    const entry = item && typeof item === 'object' && 'key' in item && 'channel' in item
      ? item as FavoriteEntry
      : isChannel(item) ? { key: item.id, channel: item, addedAt: now } : null
    if (!entry || typeof entry.key !== 'string' || !entry.key || !isChannel(entry.channel)) continue
    byKey.set(entry.key, { ...entry, addedAt: entry.addedAt || now })
    imported += 1
  }
  return { state: { ...state, favorites: [...byKey.values()].slice(0, MAX_FAVORITES), updatedAt: now }, imported }
}

/**
 * Atualiza favoritos com os grupos resolvidos no backend: chaves antigas (id
 * de variante) viram a chave do grupo e a cópia guardada ganha a URL atual.
 * Sem mudança real, devolve o mesmo estado (não dispara sincronização).
 */
export function refreshFavorites(
  state: LibraryState,
  resolved: Record<string, ChannelGroup>,
  now = Date.now(),
): LibraryState {
  let changed = false
  const seen = new Set<string>()
  const favorites: FavoriteEntry[] = []
  for (const entry of state.favorites) {
    const group = resolved[entry.key]
    const next = group && (group.key !== entry.key || group.primary.url !== entry.channel.url)
      ? { ...entry, key: group.key, channel: group.primary }
      : entry
    if (next !== entry) changed = true
    if (seen.has(next.key)) { changed = true; continue }
    seen.add(next.key)
    favorites.push(next)
  }
  return changed ? { ...state, favorites, updatedAt: now } : state
}

export function pushHistory(state: LibraryState, channel: Channel, now = Date.now()): LibraryState {
  // A chave do progresso é a do título: o filme que caiu em três fontes até
  // tocar é uma entrada só, com a fonte que ficou.
  const title = (item: Channel) => item.progress_key ?? item.id
  const history = [channel, ...state.history.filter(item => item.id !== channel.id && title(item) !== title(channel))]
    .slice(0, MAX_HISTORY)
  return { ...state, history, updatedAt: now }
}

export function removeHistory(state: LibraryState, id: string, now = Date.now()): LibraryState {
  return { ...state, history: state.history.filter(item => item.id !== id), updatedAt: now }
}

export function clearHistory(state: LibraryState, now = Date.now()): LibraryState {
  return { ...state, history: [], updatedAt: now }
}

/**
 * O progresso é do título, não da fonte. Um vídeo de poucos minutos, com menos
 * da metade da duração já salva, é outro (aviso de "fora do ar", trailer). Só a
 * proporção não basta: uma duração salva errada, de uma lista que juntava os
 * episódios, recusaria para sempre a duração certa.
 */
const SAME_TITLE_MIN_RATIO = 0.5
const NOTICE_MAX_SECONDS = 600

/** Grava a posição de um VOD; perto do fim ou no começo, remove o "continuar". */
export function saveVodProgress(
  state: LibraryState,
  channel: Channel,
  position: number,
  duration: number,
  now = Date.now(),
): LibraryState {
  if (!Number.isFinite(position) || !Number.isFinite(duration) || duration <= 0) return state
  const known = state.vodProgress[channel.id]?.duration ?? 0
  if (duration < NOTICE_MAX_SECONDS && duration < known * SAME_TITLE_MIN_RATIO) return state
  const done = position < VOD_RESUME_MIN_SECONDS || position / duration >= VOD_FINISHED_RATIO
  const vodProgress = { ...state.vodProgress }
  if (done) {
    if (!(channel.id in vodProgress)) return state
    delete vodProgress[channel.id]
  } else {
    vodProgress[channel.id] = { channel, position, duration, updatedAt: now }
    const ordered = Object.entries(vodProgress).sort(([, a], [, b]) => b.updatedAt - a.updatedAt)
    for (const [id] of ordered.slice(MAX_VOD_PROGRESS)) delete vodProgress[id]
  }
  return { ...state, vodProgress, updatedAt: now }
}

export function continueWatching(state: LibraryState): VodProgress[] {
  return Object.values(state.vodProgress).sort((a, b) => b.updatedAt - a.updatedAt)
}
