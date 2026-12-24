import { fetchVodSources } from '@/api/client'
import type { Channel, ChannelVariant, VodItem, VodSource } from '@/types'

const TMDB_IMAGE = 'https://image.tmdb.org/t/p/'
/** Um título salvo não espera mais que isto pelas fontes atuais. */
const SOURCES_TIMEOUT_MS = 2500

export type VodKind = 'movie' | 'episode' | 'recording'
export type VodPlayback = [channel: Channel, variants?: ChannelVariant[]]

export const AUDIO_TEXT: Record<string, string> = { legendado: 'Legendado', dublado: 'Dublado', dual: 'Dual áudio' }

export function tmdbImage(path: string | undefined, width: string): string {
  return path ? `${TMDB_IMAGE}${width}${path}` : ''
}

/** Título do catálogo VOD no formato que o player e a biblioteca usam. */
export function asChannel(item: VodItem, kind: VodKind): Channel {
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
 * seguinte quando uma falha.
 *
 * O progresso é do título, não da fonte: trocar de fonte retoma do ponto. A
 * chave é a fonte que já tem progresso salvo, porque a melhor pode mudar de
 * uma geração do catálogo para outra.
 */
export function vodPlayback(
  item: VodItem,
  kind: VodKind,
  { first, hasProgress }: { first?: string; hasProgress?: (id: string) => boolean } = {},
): VodPlayback {
  const sources = item.sources ?? []
  if (sources.length < 2) return [asChannel(item, kind)]
  const progressKey = [item.id, ...sources.map(source => source.id)].find(id => hasProgress?.(id)) ?? item.id
  const variants = sources.map((source): ChannelVariant => ({
    ...asChannel({ ...item, ...source, language: source.language || item.language }, kind),
    progress_key: progressKey,
    card_name: item.meta?.title || item.title,
    label: sourceLabel(source),
  }))
  return [variants.find(variant => variant.id === first) ?? variants[0], variants]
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
    const { items } = await fetchVodSources(channel.id, controller.signal)
    if (!items?.length) return [channel]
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
  } catch {
    return [channel]
  } finally {
    window.clearTimeout(timer)
  }
}
