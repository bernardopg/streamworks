import { fetchAddonStreams } from '@/api/client'
import type { AddonItem } from '@/api/client'
import { streamVariants } from '@/components/AddonSources'
import type { SourceTitle } from '@/components/AddonSources'
import type { Channel } from '@/types'
import { audioPreference, bingeGroupFor, rememberBingeGroup } from './addonPreferences'
import type { VodPlayback } from './vod'

// ADD-11: o progresso que vem de outro aparelho não traz a URL do stream. O
// título de addon é reaberto pelo id: pede os streams de agora e toca o
// primeiro, na ordem do servidor (áudio preferido, mesma fonte do episódio
// anterior).

const TITLE_KEY = /^addon:(movie|episode):(.+)$/s
const STREAMS_TIMEOUT_MS = 15_000

function parse(channel: Channel): { kind: 'movie' | 'episode'; id: string; type: string } | null {
  const match = TITLE_KEY.exec(channel.progress_key ?? channel.id)
  if (!match) return null
  const kind = match[1] as 'movie' | 'episode'
  return { kind, id: match[2], type: channel.title_ref?.addon_type || (kind === 'movie' ? 'movie' : 'series') }
}

/** Título de addon salvo sem URL: precisa pedir os streams antes de tocar. */
export function needsAddonStreams(channel: Channel): boolean {
  return !channel.url && parse(channel) !== null
}

/** Streams atuais do título, ou `null` se nenhum addon tem um que toque. */
export async function addonPlayback(channel: Channel): Promise<VodPlayback | null> {
  const title = parse(channel)
  if (!title) return null
  const series = channel.title_ref?.series_id ?? ''
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), STREAMS_TIMEOUT_MS)
  try {
    const { streams } = await fetchAddonStreams(title.type, title.id, controller.signal, [], {
      audio: audioPreference(), binge: series ? bingeGroupFor(series) : '',
    })
    const source: SourceTitle = {
      id: title.id, name: channel.title, poster: channel.logo, genre: channel.catalog?.genre ?? '', kind: title.kind, ref: channel.title_ref,
    }
    const found = [...streamVariants(streams, source, [], {}, { type: title.type, id: title.id })]
    // ADD-21: AceStream é P2P e nunca abre sozinho. Fica entre as fontes, para a
    // troca à mão; sendo só ele, a ficha abre e o usuário decide.
    const chosen = found.find(([, variant]) => variant.resolver?.kind !== 'acestream')
    if (!chosen) return null
    const [stream, first] = chosen
    if (series && stream.binge_group) rememberBingeGroup(series, stream.binge_group)
    const variants = found.map(([, variant]) => variant)
    return variants.length > 1 ? [first, [first, ...variants.filter(variant => variant !== first)]] : [first]
  } catch {
    return null
  } finally {
    window.clearTimeout(timer)
  }
}

/** A ficha do título na prateleira de addons, para escolher a fonte à mão. */
export function addonItem(channel: Channel): AddonItem | null {
  const title = parse(channel)
  if (!title) return null
  const ref = channel.title_ref
  return {
    id: ref?.series_id || title.id,
    type: title.type,
    name: ref?.series_title || channel.title,
    poster: channel.logo,
    poster_shape: 'poster',
    background: '',
    release_info: '',
    genres: [],
    description: '',
    imdb_rating: '',
    runtime: '',
  }
}
