import { workspace as normalize } from './workspace'
import type { PreferencesDocument, ProgressRecord } from '@/api/client'
import type { Channel, ChannelGroup, TitleRef } from '@/types'
import { compareProgress, compareProgressPoint } from './progressOrder'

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
/** O mesmo limite do servidor (`watch_progress.MAX_TITLES`). */
export const MAX_VOD_PROGRESS = 1000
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
  /** Assistido até o fim: sai de "continuar" e conta para o próximo episódio. */
  finished?: boolean
  /** Tirado da lista. O registro fica, para outro aparelho não o trazer de volta. */
  deleted?: boolean
}

export interface LibraryState {
  workspace?: import('./workspace').Workspace
  updatedAt: number
  favorites: FavoriteEntry[]
  history: Channel[]
  vodProgress: Record<string, VodProgress>
  favoritesBase?: FavoritesBase
}

/** A lista de favoritos do servidor que este aparelho já incorporou. */
export interface FavoritesBase {
  revision: string
  keys: string[]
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
  const base = raw?.favoritesBase
  return {
    ...(base && typeof base.revision === 'string' && Array.isArray(base.keys) ? { favoritesBase: base } : {}),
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

/** `progress` do servidor 1.28, como ele o entrega: título -> registro com o canal. */
export type LegacyProgress = Record<string, unknown>

/** O que o servidor 1.28 aceita (`hub_preferences.py` daquela versão). */
const LEGACY_TITLES = 1000
const LEGACY_BYTES = 1024 * 1024
/** Folga para as pequenas diferenças entre o JSON daqui e o do Python. */
const LEGACY_MARGIN = 1024

/** Tamanho do valor no JSON do servidor, que separa itens com `, ` e `: `. */
function wireSize(value: unknown): number {
  const text = new TextEncoder().encode(JSON.stringify(value) ?? '').length
  const separators = (item: unknown): number => {
    if (!item || typeof item !== 'object') return 0
    const values = Object.values(item).filter(entry => entry !== undefined)
    return (Array.isArray(item) ? 1 : 2) * values.length + values.reduce<number>((sum, entry) => sum + separators(entry), 0)
  }
  return text + separators(value)
}

const stampOf = (entry: unknown) => Number((entry as Partial<VodProgress> | null)?.updatedAt) || 0

/**
 * O progresso para o servidor 1.28, que troca o mapa inteiro pelo que recebe.
 *
 * Parte do que ele tem agora, inclusive o que este Hub não entende, e muda só o que
 * foi visto aqui depois. Sai apenas o que a pessoa terminou ou tirou da lista neste
 * aparelho e, acima do limite daquele servidor, o mais antigo.
 */
export function legacyProgress(state: LibraryState, received: LegacyProgress, room = Infinity): LegacyProgress {
  const merged: LegacyProgress = { ...received }
  const added: [string, VodProgress][] = []
  for (const [id, entry] of Object.entries(state.vodProgress)) {
    // O Android antigo gravava o filme como `vod:vod_…`.
    const key = id in received ? id : `vod:${id}` in received ? `vod:${id}` : id
    const known = received[key] as VodProgress | undefined
    if (known && stampOf(known) >= entry.updatedAt) continue
    if (entry.finished || entry.deleted) delete merged[key]
    else if (known) {
      // Sem a URL, aquele Hub não reabre um título de addon: fica a que ele tinha.
      const channel = entry.channel.url ? entry.channel : known.channel
      merged[key] = { channel, position: entry.position, duration: entry.duration, updatedAt: entry.updatedAt }
    } else added.push([key, entry])
  }
  let left = room - wireSize(merged)
  for (const [key, entry] of added.sort(([, a], [, b]) => b.updatedAt - a.updatedAt)) {
    const cost = wireSize({ [key]: entry })
    if (cost > left) continue
    left -= cost
    merged[key] = entry
  }
  const entries = Object.entries(merged)
  if (entries.length <= LEGACY_TITLES) return merged
  return Object.fromEntries(entries.sort(([, a], [, b]) => stampOf(b) - stampOf(a)).slice(0, LEGACY_TITLES))
}

/**
 * Favoritos, recentes e navegação. O progresso tem gravação própria, por título.
 *
 * `legacy` é o `vod_progress` que o servidor 1.28 acabou de entregar. Sem ele, o campo
 * vai nulo de propósito: o servidor atual o ignora, e o 1.28, se tomou o lugar dele
 * com a página aberta, recusa o documento inteiro em vez de zerar o progresso.
 */
export function toDocument(state: LibraryState, legacy: LegacyProgress | null = null): PreferencesDocument {
  const document = {
    workspace: state.workspace,
    updated_at: state.updatedAt,
    favorites: state.favorites,
    history: state.history,
  }
  if (!legacy) return { ...document, vod_progress: null }
  const room = LEGACY_BYTES - LEGACY_MARGIN - wireSize({ ...document, vod_progress: {} })
  return { ...document, vod_progress: legacyProgress(state, legacy, room) }
}

/** O servidor 1.28 precisa receber alguma coisa que só este aparelho viu? */
export function legacyBehind(state: LibraryState, received: LegacyProgress): boolean {
  const next = toDocument(state, received).vod_progress as LegacyProgress
  const keys = Object.keys(next)
  return keys.length !== Object.keys(received).length || keys.some(key => stampOf(next[key]) !== stampOf(received[key]))
}

/**
 * Marca da próxima mudança do documento: sempre maior que a última conhecida. Com o
 * relógio atrasado, a hora daqui perderia para a que o servidor já tem, e a mudança
 * nunca seria enviada.
 */
function nextStamp(state: LibraryState, now = Date.now()): number {
  return Math.max(now, state.updatedAt + 1)
}

/**
 * Junta os favoritos do servidor com o que mudou aqui desde a última lista lida.
 *
 * Sem isso, um aparelho atrasado que só abriu um canal mandava a lista velha e
 * apagava os favoritos feitos nos outros. Sem saber o que ele já tinha lido,
 * nada é tratado como exclusão.
 */
export function rebaseFavorites(state: LibraryState, server: FavoriteEntry[], revision: string): LibraryState {
  const base = state.favoritesBase
  if (base?.revision === revision) return state
  const read = new Set(base?.keys ?? [])
  const local = new Map(state.favorites.map(entry => [entry.key, entry]))
  const remote = new Set(server.map(entry => entry.key))
  const added = state.favorites.filter(entry => !remote.has(entry.key) && !read.has(entry.key))
  const kept = server.filter(entry => local.has(entry.key) || !read.has(entry.key))
  // No limite, quem fica de fora é o que ainda não foi gravado.
  const favorites = [...added.slice(0, Math.max(0, MAX_FAVORITES - kept.length)), ...kept]
  const changed = added.length > 0 || kept.length !== server.length
  return {
    ...state,
    favorites,
    favoritesBase: { revision, keys: server.map(entry => entry.key) },
    ...(changed ? { updatedAt: nextStamp(state) } : {}),
  }
}

export function fromDocument(document: PreferencesDocument): LibraryState {
  const state = sanitize({
    workspace: document.workspace,
    updatedAt: document.updated_at,
    favorites: document.favorites as FavoriteEntry[],
    history: document.history as Channel[],
    // Servidor anterior à ADD-11 só tem o campo antigo.
    vodProgress: document.progress ? {} : (document.vod_progress ?? {}) as Record<string, VodProgress>,
  })
  return document.progress ? mergeProgress(state, document.progress) : state
}

/** O título como vai para o servidor: o que o identifica, nunca a URL nem os cabeçalhos. */
export function toRecord(entry: VodProgress): ProgressRecord {
  if (entry.deleted) return { updated_at: entry.updatedAt, deleted: true }
  const { channel } = entry
  return {
    ...channel.title_ref,
    updated_at: entry.updatedAt,
    // A mesma precisão do servidor: o empate precisa ver os mesmos números.
    position: Math.round(entry.position * 10) / 10,
    duration: Math.round(entry.duration * 10) / 10,
    finished: Boolean(entry.finished),
    kind: channel.catalog?.kind,
    title: channel.card_name || channel.title,
    logo: channel.logo,
    ...(channel.source_ids?.length ? { ids: channel.source_ids } : {}),
  }
}

const REF_FIELDS = ['series_id', 'series_title', 'season', 'episode', 'addon_type', 'imdb', 'tmdb'] as const

/**
 * O registro do servidor no formato da biblioteca. Se este aparelho já tocou o
 * título, a URL dele fica: é um atalho local, que não sai daqui.
 */
export function fromRecord(key: string, record: ProgressRecord, local?: VodProgress): VodProgress {
  const ref = Object.fromEntries(REF_FIELDS.filter(name => record[name] != null).map(name => [name, record[name]])) as TitleRef
  const channel = completeChannel({
    group: key.startsWith('addon:') ? 'Addons' : 'Cinema',
    quality: 'HD',
    tvg_id: key,
    ...local?.channel,
    id: key,
    title: record.title || local?.channel.title || '',
    logo: record.logo || local?.channel.logo || '',
    ...(record.kind ? { catalog: { ...local?.channel.catalog, kind: record.kind } } : {}),
    ...(record.ids?.length ? { source_ids: record.ids } : {}),
    ...(Object.keys(ref).length ? { title_ref: ref } : {}),
  } as Channel)
  return {
    channel,
    position: record.position ?? 0,
    duration: record.duration ?? 0,
    updatedAt: record.updated_at,
    ...(record.finished ? { finished: true } : {}),
    ...(record.deleted ? { deleted: true } : {}),
  }
}

/**
 * Vence a marca mais nova por título; no empate, a mesma regra do servidor. Se os
 * dois têm o mesmo ponto, vale a descrição do servidor. Sem mudança, devolve o
 * mesmo estado.
 */
export function mergeProgress(state: LibraryState, records: Record<string, ProgressRecord>): LibraryState {
  const vodProgress = { ...state.vodProgress }
  let changed = false
  for (const [key, record] of Object.entries(records)) {
    const local = vodProgress[key]
    const adopted = fromRecord(key, record, local)
    if (local) {
      const mine = toRecord(local)
      const order = compareProgressPoint(mine, record)
      if (order > 0 || (order === 0 && compareProgress(mine, toRecord(adopted)) === 0)) continue
    }
    vodProgress[key] = adopted
    changed = true
  }
  return changed ? { ...state, vodProgress: prune(vodProgress) } : state
}

/**
 * Aplica a resposta do servidor aos títulos enviados. A marca que ele devolve
 * vale mesmo sendo menor: é a deste relógio adiantado, corrigida. Título que
 * mudou enquanto o envio corria fica como está e vai no próximo.
 */
export function settleProgress(
  state: LibraryState,
  sent: Record<string, VodProgress>,
  records: Record<string, ProgressRecord>,
): LibraryState {
  const vodProgress = { ...state.vodProgress }
  let changed = false
  for (const [key, record] of Object.entries(records)) {
    if (!sent[key] || vodProgress[key] !== sent[key] || compareProgressPoint(toRecord(sent[key]), record) === 0) continue
    vodProgress[key] = fromRecord(key, record, vodProgress[key])
    changed = true
  }
  return mergeProgress(changed ? { ...state, vodProgress } : state, records)
}

/** O que se sabe do servidor sobre cada título. */
export interface ProgressKnowledge {
  /** O último registro que ele mostrou. */
  records: Map<string, ProgressRecord>
  /**
   * Marca entregue e não guardada: ele podou o título por falta de espaço.
   * Reenviar a mesma marca teria a mesma resposta, para sempre.
   */
  refused: Map<string, number>
}

/** Títulos em que este aparelho vence o servidor, os mais recentes primeiro. */
export function pendingProgress(state: LibraryState, known: ProgressKnowledge, limit: number): Record<string, VodProgress> {
  return Object.fromEntries(Object.entries(state.vodProgress)
    .filter(([key, entry]) => {
      if (entry.updatedAt <= (known.refused.get(key) ?? -1)) return false
      const record = known.records.get(key)
      return !record || compareProgressPoint(toRecord(entry), record) > 0
    })
    .sort(([, a], [, b]) => b.updatedAt - a.updatedAt)
    .slice(0, limit))
}

function prune(vodProgress: Record<string, VodProgress>): Record<string, VodProgress> {
  const entries = Object.entries(vodProgress)
  if (entries.length <= MAX_VOD_PROGRESS) return vodProgress
  return Object.fromEntries(entries.sort(([, a], [, b]) => b.updatedAt - a.updatedAt).slice(0, MAX_VOD_PROGRESS))
}

export function favoriteKeys(state: LibraryState): Set<string> {
  return new Set(state.favorites.map(entry => entry.key))
}

export function groupIsFavorite(keys: Set<string>, group: Pick<ChannelGroup, 'key' | 'variants'>): boolean {
  return keys.has(group.key) || group.variants.some(variant => keys.has(variant.id))
}

/** Dá ao estado uma marca nova, para ele ser enviado. */
export function touch(state: LibraryState): LibraryState {
  return { ...state, updatedAt: nextStamp(state) }
}

export function toggleFavorite(state: LibraryState, group: ChannelGroup, now = Date.now()): LibraryState {
  const ids = new Set([group.key, ...group.variants.map(variant => variant.id)])
  const remaining = state.favorites.filter(entry => !ids.has(entry.key))
  const favorites = remaining.length !== state.favorites.length
    ? remaining
    : [{ key: group.key, channel: group.primary, addedAt: now }, ...state.favorites].slice(0, MAX_FAVORITES)
  return { ...state, favorites, updatedAt: nextStamp(state, now) }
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
  return { state: { ...state, favorites: [...byKey.values()].slice(0, MAX_FAVORITES), updatedAt: nextStamp(state, now) }, imported }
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
  return changed ? { ...state, favorites, updatedAt: nextStamp(state, now) } : state
}

export function pushHistory(state: LibraryState, channel: Channel, now = Date.now()): LibraryState {
  // A chave do progresso é a do título: o filme que caiu em três fontes até
  // tocar é uma entrada só, com a fonte que ficou.
  const title = (item: Channel) => item.progress_key ?? item.id
  const history = [channel, ...state.history.filter(item => item.id !== channel.id && title(item) !== title(channel))]
    .slice(0, MAX_HISTORY)
  return { ...state, history, updatedAt: nextStamp(state, now) }
}

export function removeHistory(state: LibraryState, id: string, now = Date.now()): LibraryState {
  return { ...state, history: state.history.filter(item => item.id !== id), updatedAt: nextStamp(state, now) }
}

export function clearHistory(state: LibraryState, now = Date.now()): LibraryState {
  return { ...state, history: [], updatedAt: nextStamp(state, now) }
}

/**
 * O progresso é do título, não da fonte. Um vídeo de poucos minutos, com menos
 * da metade da duração já salva, é outro (aviso de "fora do ar", trailer). Só a
 * proporção não basta: uma duração salva errada, de uma lista que juntava os
 * episódios, recusaria para sempre a duração certa.
 */
const SAME_TITLE_MIN_RATIO = 0.5
const NOTICE_MAX_SECONDS = 600

/**
 * As entradas salvas do mesmo título, seguindo `source_ids` nos dois sentidos:
 * a fonte principal muda de um catálogo para outro, e A guarda B sem B saber de A.
 */
function sameTitle(state: LibraryState, channel: Channel): string[] {
  const links = new Map<string, Set<string>>()
  const link = (left: string, right: string) => links.set(left, (links.get(left) ?? new Set()).add(right))
  for (const { id, source_ids } of [channel, ...Object.values(state.vodProgress).map(entry => entry.channel)]) {
    for (const source of source_ids ?? []) {
      link(id, source)
      link(source, id)
    }
  }
  const found = new Set([channel.id])
  // O `Set` visita também o que entra durante a volta.
  for (const id of found) links.get(id)?.forEach(other => found.add(other))
  return [...found].filter(id => state.vodProgress[id] && !state.vodProgress[id].deleted)
}

/**
 * Grava a posição de um VOD. Perto do fim, o título fica como assistido; no
 * começo, sai do "continuar". A marca passa sempre da que este aparelho já viu:
 * com o relógio atrasado, a posição nova perderia para a que ela substitui.
 */
export function saveVodProgress(
  state: LibraryState,
  channel: Channel,
  position: number,
  duration: number,
  now = Date.now(),
): LibraryState {
  if (!Number.isFinite(position) || !Number.isFinite(duration) || duration <= 0) return state
  const known = state.vodProgress[channel.id]
  if (duration < NOTICE_MAX_SECONDS && duration < (known?.duration ?? 0) * SAME_TITLE_MIN_RATIO) return state
  const finished = position / duration >= VOD_FINISHED_RATIO
  let entry: VodProgress
  const updatedAt = Math.max(now, (known?.updatedAt ?? 0) + 1)
  if (finished) {
    if (known?.finished) return state
    entry = { channel, position, duration, updatedAt, finished }
  } else if (position < VOD_RESUME_MIN_SECONDS) {
    // Rever o começo de um título assistido não o desmarca.
    if (!known || known.deleted || known.finished) return state
    // A exclusão vale para o título: cada fonte passa da própria data, senão a
    // mais nova o traria de volta. Uma data só para todas não serve: o servidor
    // corta a que está muito no futuro, e com ela cairia a das outras.
    const removed = Object.fromEntries(sameTitle(state, known.channel).map(id => {
      const { channel: saved, updatedAt: last } = state.vodProgress[id]
      return [id, { channel: saved, position: 0, duration: 0, updatedAt: Math.max(now, last + 1), deleted: true }]
    }))
    return { ...state, vodProgress: prune({ ...state.vodProgress, ...removed }) }
  } else {
    entry = { channel, position, duration, updatedAt }
  }
  return { ...state, vodProgress: prune({ ...state.vodProgress, [channel.id]: entry }) }
}

/** O ponto de um título em andamento; assistido ou tirado da lista não tem. */
export function resumePoint(state: LibraryState, id: string): VodProgress | undefined {
  const entry = state.vodProgress[id]
  return entry && !entry.finished && !entry.deleted ? entry : undefined
}

export function continueWatching(state: LibraryState): VodProgress[] {
  return Object.values(state.vodProgress)
    .filter(entry => !entry.finished && !entry.deleted)
    .sort((a, b) => b.updatedAt - a.updatedAt)
}
