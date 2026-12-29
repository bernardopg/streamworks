import { fetchVodSources } from '@/api/client'
import type { Channel, ChannelVariant, TitleRef, VodItem, VodMeta, VodSeries, VodSource } from '@/types'
import type { VodProgress } from './library'

const TMDB_IMAGE = 'https://image.tmdb.org/t/p/'
/** Um título salvo não espera mais que isto pelas fontes atuais. */
const SOURCES_TIMEOUT_MS = 2500
/** Fontes guardadas com um título salvo: cada uma é uma chance de reencontrá-lo. */
export const MAX_SOURCE_IDS = 6

export type VodKind = 'movie' | 'episode' | 'recording'
export type VodPlayback = [channel: Channel, variants?: ChannelVariant[]]

export const AUDIO_TEXT: Record<string, string> = { legendado: 'Legendado', dublado: 'Dublado', dual: 'Dual áudio' }

export function tmdbImage(path: string | undefined, width: string): string {
  return path ? `${TMDB_IMAGE}${width}${path}` : ''
}

/**
 * Nome do episódio na página da série. Sem nome na fonte e no TMDB o servidor
 * manda `null`, e o texto é daqui. O servidor antigo não manda o campo: vale o
 * título cru, como antes.
 */
export function episodeLabel(item: VodItem): string {
  if (item.episode_title) return item.episode_title
  return item.episode_title === null && item.episode != null ? `Episódio ${item.episode}` : item.title
}

/** Ids públicos da ficha, os que o Trakt e o SIMKL conhecem. */
function publicIds(meta: VodMeta | null | undefined): TitleRef {
  return {
    ...(meta?.imdb_id ? { imdb: meta.imdb_id } : {}),
    ...(meta?.tmdb_id ? { tmdb: meta.tmdb_id } : {}),
  }
}

/** ADD-11: a que série o episódio pertence; sem número ele não tem próximo. */
export function episodeRef(series: VodSeries, item: VodItem): TitleRef {
  return {
    ...publicIds(series.meta),
    series_id: series.id,
    series_title: series.meta?.title || series.title,
    ...(item.season != null ? { season: item.season } : {}),
    ...(item.episode != null ? { episode: item.episode } : {}),
  }
}

/** Título do catálogo VOD no formato que o player e a biblioteca usam. */
export function asChannel(item: VodItem, kind: VodKind, ref: TitleRef = kind === 'movie' ? publicIds(item.meta) : {}): Channel {
  const quality = ['SD', 'HD', 'FHD', '4K'].includes(item.quality ?? '')
    ? item.quality as Channel['quality']
    : 'HD'
  return {
    id: item.id,
    title: item.title,
    url: item.url,
    headers: item.headers,
    logo: tmdbImage(item.meta?.poster_path, 'w342') || item.logo,
    group: item.genre || 'Cinema',
    group_raw: item.genre,
    genre: item.genre,
    source: item.source,
    quality,
    tvg_id: item.id,
    ...(item.audio ? { audio: item.audio } : {}),
    ...(Object.keys(ref).length ? { title_ref: ref } : {}),
    catalog: {
      country: item.country,
      language: item.language,
      kind,
      genre: item.genre,
      quality,
      validation_status: 'ok',
    },
  }
}

function sourceLabel(source: VodSource): string {
  return [AUDIO_TEXT[source.audio ?? ''], source.quality].filter(Boolean).join(' · ') || source.title
}

/**
 * O que entregar ao player: a melhor fonte e as outras, para ele cair na
 * seguinte quando uma falha. O progresso é do título, não da fonte.
 */
export function vodPlayback(item: VodItem, kind: VodKind, first?: string, ref?: TitleRef): VodPlayback {
  const sources = item.sources ?? []
  if (sources.length < 2) return [asChannel(item, kind, ref)]
  const variants = sources.map((source): ChannelVariant => ({
    ...asChannel({ ...item, ...source, language: source.language || item.language }, kind, ref),
    progress_key: item.id,
    card_name: item.meta?.title || item.title,
    label: sourceLabel(source),
  }))
  return [variants.find(variant => variant.id === first) ?? variants[0], variants]
}

/** Todos os ids pelos quais um filme ou episódio salvo pode ser reconhecido. */
function titleIds(channel: Channel): string[] {
  return [channel.id, ...(channel.source_ids ?? []), channel.progress_key]
    .filter((id): id is string => Boolean(id?.startsWith('vod_')))
}

/**
 * Liga o título ao progresso que ele já tem, qualquer que seja a tela que o
 * abriu. O id da melhor fonte pode mudar ou sair de uma geração do catálogo
 * para outra: vale o registro mais recente (`progress` vem nessa ordem) que
 * tenha uma fonte em comum. As fontes de agora seguem junto, para o título ser
 * reencontrado depois.
 */
export function withProgress(
  channel: Channel,
  variants: ChannelVariant[] | undefined,
  progress: VodProgress[],
): VodPlayback {
  if (!channel.id.startsWith('vod_')) return variants ? [channel, variants] : [channel]
  const ids = new Set([channel, ...(variants ?? [])].flatMap(titleIds))
  const saved = progress.find(entry => titleIds(entry.channel).some(id => ids.has(id)))
  const key = saved?.channel.id ?? channel.progress_key ?? channel.id
  const others = (variants?.length ? variants.map(variant => variant.id) : channel.source_ids ?? [])
    .filter(id => id !== key)
    .slice(0, MAX_SOURCE_IDS)
  const linked = <T extends Channel>(value: T): T => ({
    ...value,
    progress_key: key,
    ...(others.length ? { source_ids: others } : {}),
  })
  return variants ? [linked(channel), variants.map(linked)] : [linked(channel)]
}

/** O registro de progresso: o título, com a fonte que está tocando na frente. */
export function progressEntry(channel: Channel): Channel {
  const key = channel.progress_key ?? channel.id
  if (key === channel.id) return channel
  if (!channel.id.startsWith('vod_')) return { ...channel, id: key }
  const others = (channel.source_ids ?? []).filter(id => id !== channel.id)
  return { ...channel, id: key, source_ids: [channel.id, ...others].slice(0, MAX_SOURCE_IDS) }
}

/** Fontes atuais do primeiro id que o catálogo ainda conhece. */
async function currentSources(ids: string[], signal: AbortSignal): Promise<VodSource[]> {
  for (const id of ids) {
    try {
      const { items } = await fetchVodSources(id, signal)
      if (items?.length) return items
    } catch {
      // Fora do catálogo (404): tenta o id seguinte, se ainda houver tempo.
      if (signal.aborted) break
    }
  }
  return []
}

/**
 * Retoma um título salvo. A URL guardada pode ter morrido: as fontes atuais
 * vêm do servidor, com a guardada na frente enquanto ela existir. Sem
 * resposta a tempo, toca o que estava salvo.
 */
export async function resumeVod(channel: Channel): Promise<VodPlayback> {
  if (!channel.id.startsWith('vod_')) return [channel]
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), SOURCES_TIMEOUT_MS)
  try {
    const items = await currentSources([...new Set(titleIds(channel))], controller.signal)
    if (!items.length) return [channel]
    const ordered = [...items].sort((a, b) => Number(b.url === channel.url) - Number(a.url === channel.url))
    const variants = ordered.map((source): ChannelVariant => ({
      ...channel,
      id: source.id,
      url: source.url,
      headers: source.headers,
      source: source.source,
      audio: source.audio,
      progress_key: channel.progress_key ?? channel.id,
      card_name: channel.card_name ?? channel.title,
      label: sourceLabel(source),
    }))
    return variants.length > 1 ? [variants[0], variants] : [variants[0]]
  } finally {
    window.clearTimeout(timer)
  }
}
