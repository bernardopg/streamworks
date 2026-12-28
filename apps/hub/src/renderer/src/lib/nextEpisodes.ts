import { fetchAddonMeta, fetchVodEpisodes } from '@/api/client'
import type { Channel, TitleRef, VodItem } from '@/types'
import type { VodProgress } from './library'
import { episodeLabel, vodPlayback } from './vod'
import type { VodPlayback } from './vod'

// ADD-11: "Próximos episódios" sai do progresso. Uma série entra quando o
// último episódio visto foi até o fim; se ele parou no meio, a série já está em
// "Continuar assistindo".

/** Séries consultadas: um pedido cada, dois quando a temporada acabou. */
export const MAX_NEXT_SERIES = 8
/** Pedidos ao mesmo tempo, para o Cinema não disputar o servidor com o resto da tela. */
export const NEXT_CONCURRENCY = 3

export interface SeriesPoint {
  id: string
  title: string
  logo: string
  season: number
  episode: number
  ref: TitleRef
  updatedAt: number
  /** Episódios com registro (`temporada:episódio`), vistos ou em andamento. */
  seen: Set<string>
}

export interface NextEpisode {
  key: string
  series: string
  label: string
  logo: string
  /** Do catálogo, pronto para tocar; de addon, sem URL (os streams vêm ao abrir). */
  playback: VodPlayback
}

const mark = (season: number, episode: number) => `${season}:${episode}`

/** As séries à espera do próximo episódio, a mais recente primeiro. */
export function waitingSeries(progress: Record<string, VodProgress>): SeriesPoint[] {
  const groups = new Map<string, { entry: VodProgress; ref: TitleRef; season: number; episode: number }[]>()
  for (const entry of Object.values(progress)) {
    const ref = entry.channel.title_ref
    if (entry.deleted || !ref?.series_id || ref.season == null || ref.episode == null) continue
    const key = `${ref.addon_type ?? ''}|${ref.series_id}`
    groups.set(key, [...groups.get(key) ?? [], { entry, ref, season: ref.season, episode: ref.episode }])
  }
  const waiting: SeriesPoint[] = []
  for (const episodes of groups.values()) {
    const last = episodes.reduce((a, b) => (b.entry.updatedAt > a.entry.updatedAt ? b : a))
    if (!last.entry.finished) continue
    waiting.push({
      id: last.ref.series_id!,
      title: last.ref.series_title || last.entry.channel.title,
      logo: last.entry.channel.logo,
      season: last.season,
      episode: last.episode,
      ref: last.ref,
      updatedAt: last.entry.updatedAt,
      seen: new Set(episodes.map(item => mark(item.season, item.episode))),
    })
  }
  return waiting.sort((a, b) => b.updatedAt - a.updatedAt).slice(0, MAX_NEXT_SERIES)
}

interface Numbered { season?: number | null; episode?: number | null }

/** O primeiro depois do último visto; se ele já tem registro, não há o que sugerir. */
function following<T extends Numbered>(point: SeriesPoint, items: T[]): T | null {
  const order = (item: Numbered) => (item.season ?? 0) * 100_000 + (item.episode ?? 0)
  const current = order(point)
  const [next] = items
    .filter(item => item.season != null && item.episode != null && order(item) > current)
    .sort((a, b) => order(a) - order(b))
  return next && !point.seen.has(mark(next.season!, next.episode!)) ? next : null
}

async function fromCatalog(point: SeriesPoint): Promise<NextEpisode | null> {
  const first = await fetchVodEpisodes(point.id, point.season)
  const numbered = (items: VodItem[], season: number) => items.map(item => ({ ...item, season: item.season ?? season }))
  let next = following(point, numbered(first.items ?? [], point.season))
  if (!next) {
    // Já há registro de um episódio posterior desta temporada: ela não acabou.
    const more = (first.items ?? []).some(item => (item.episode ?? 0) > point.episode)
    const season = (first.seasons ?? []).map(item => item.season).filter(value => value > point.season).sort((a, b) => a - b)[0]
    if (more || season === undefined) return null
    next = following(point, numbered((await fetchVodEpisodes(point.id, season)).items ?? [], season))
  }
  if (!next) return null
  const title = first.series?.meta?.title || point.title
  const ref = { ...point.ref, series_title: title, season: next.season!, episode: next.episode! }
  return {
    key: next.id,
    series: title,
    label: `T${next.season}E${next.episode} · ${episodeLabel(next)}`,
    logo: point.logo || next.logo,
    playback: vodPlayback(next, 'episode', undefined, ref),
  }
}

async function fromAddon(point: SeriesPoint, now: number): Promise<NextEpisode | null> {
  const { meta } = await fetchAddonMeta(point.ref.addon_type!, point.id)
  // Episódio que ainda não foi ao ar não toca; sem data, vale a lista do addon.
  const next = following(point, (meta?.videos ?? []).filter(video => !(Date.parse(video.released) > now)))
  if (!next) return null
  const title = meta?.name || point.title
  const channel: Channel = {
    id: `addon:episode:${next.id}`,
    title: `${title} · T${next.season}E${next.episode}`,
    url: '',
    logo: meta?.poster || point.logo,
    group: 'Addons',
    source: '',
    quality: 'HD',
    tvg_id: next.id,
    catalog: { kind: 'episode' },
    title_ref: { ...point.ref, series_title: title, season: next.season!, episode: next.episode! },
  }
  return {
    key: channel.id,
    series: title,
    label: `T${next.season}E${next.episode} · ${next.title || `Episódio ${next.episode}`}`,
    logo: channel.logo,
    playback: [channel],
  }
}

/** O próximo episódio de cada série; a que falha ou acabou fica de fora. */
export async function nextEpisodes(points: SeriesPoint[], now = Date.now()): Promise<NextEpisode[]> {
  const found: (NextEpisode | null)[] = points.map(() => null)
  const waiting = [...points.entries()]
  const worker = async () => {
    for (let task = waiting.shift(); task; task = waiting.shift()) {
      const [index, point] = task
      found[index] = await (point.ref.addon_type ? fromAddon(point, now) : fromCatalog(point)).catch(() => null)
    }
  }
  await Promise.all(Array.from({ length: NEXT_CONCURRENCY }, worker))
  return found.filter((item): item is NextEpisode => item !== null)
}
