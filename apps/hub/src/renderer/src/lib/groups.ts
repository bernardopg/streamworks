import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import type { FavoriteEntry } from './library'

// Um card por canal e país, separado no servidor. As chaves são "ESPN"
// (Brasil), "ESPN@US" (demais países) e, para fonte sem país quando o Brasil já
// ocupa a chave sem sufixo, "ESPN@ZZ". Aqui só se traduz o favorito gravado
// antes dessa separação.
const HOME = 'BR'
const UNKNOWN_EDITION = 'ZZ'
const EDITION_KEY = /^(.+)@([A-Z]{2,5})$/

/** País declarado do canal; vazio quando desconhecido. */
export function channelCountry(channel: Pick<Channel, 'country' | 'catalog'>): string {
  return (channel.country ?? channel.catalog?.country ?? '').trim().toUpperCase()
}

/** Chaves que podem achar um favorito, da exata para a de compatibilidade. */
function favoriteKeys({ key, channel }: FavoriteEntry): string[] {
  const edition = EDITION_KEY.exec(key)
  // Sem o Brasil no catálogo, a edição sem país fica com a chave sem sufixo.
  if (edition) return [key, edition[1]]
  // Favorito de id de fonte (v1 e Android): não há chave de card para derivar.
  if (key === channel.id) return [key]
  // Favorito anterior à separação guardou a chave sem país de qualquer edição.
  const country = channelCountry(channel) || (channel.country === '' ? UNKNOWN_EDITION : HOME)
  return country === HOME ? [key] : [key, `${key}@${country}`]
}

/** Chaves a pedir: as exatas primeiro, porque o pedido tem teto. */
export function favoriteLookupKeys(entries: FavoriteEntry[]): string[] {
  return [
    ...entries.map(entry => entry.key),
    ...entries.flatMap(entry => favoriteKeys(entry).slice(1)),
  ]
}

/**
 * Card atual de um favorito. Sem a edição dele no catálogo devolve
 * `undefined`: o favorito fica com a cópia guardada em vez de passar em
 * silêncio para o canal de outro país.
 */
export function resolveFavorite(entry: FavoriteEntry, found: Record<string, ChannelGroup>): ChannelGroup | undefined {
  const editions = favoriteKeys(entry).flatMap(key => found[key] ?? [])
  const suffix = EDITION_KEY.exec(entry.key)?.[2]
  // A chave antiga pode ser reutilizada por uma edição sem país. Não
  // substituir o favorito BR por ela, nem fazer a troca inversa no retorno.
  const saved = channelCountry(entry.channel)
  const wanted = suffix === UNKNOWN_EDITION ? '' : suffix ?? saved
  const explicit = Boolean(suffix || saved) || entry.channel.country === ''
  const candidates = explicit
    ? editions.filter(edition => (edition.country ?? '').toUpperCase() === wanted)
    : editions
  const ids = new Set([entry.key, entry.channel.id])
  return candidates.find(edition => edition.variants?.some(variant => ids.has(variant.id)))
    ?? candidates.find(edition => edition.key === entry.key)
    ?? (candidates.length === 1 ? candidates[0] : undefined)
}

/** Envolve um Channel avulso (favorito/histórico) em um ChannelGroup de 1 variante,
 * para que linhas virtuais reusem o mesmo ChannelCard das categorias agrupadas. */
export function channelToGroup(channel: Channel): ChannelGroup {
  const variant: ChannelVariant = {
    ...channel,
    label: `${channel.quality} · ${channel.source || 'fonte'}`,
  }
  return {
    key: channel.id,
    display_name: channel.title,
    brand: channel.title,
    logo: channel.logo,
    logo_candidates: channel.logo_candidates,
    group: channel.group,
    country: channelCountry(channel),
    quality: channel.quality,
    qualities: [channel.quality],
    variant_count: 1,
    categories: channel.categories,
    primary: variant,
    variants: [variant],
  }
}
