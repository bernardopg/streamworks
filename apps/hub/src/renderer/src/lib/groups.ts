import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import type { FavoriteEntry } from './library'

// Um card por canal e país. A lista de fontes do card é também a fila de
// fallback do player: num card misto, a queda da ESPN brasileira abria a
// americana. O servidor novo já separa e a chave dele vale como veio. Servidor
// ou índice anterior a 2026-12-22 ainda manda o card misto; ele é separado
// aqui com as mesmas chaves, para o favorito servir nos dois:
// "ESPN" (Brasil), "ESPN@US" (demais países) e, para fonte sem país quando o
// Brasil já ocupa a chave sem sufixo, "ESPN@ZZ".
const HOME = 'BR'
const UNKNOWN_EDITION = 'ZZ'
const EDITION_KEY = /^(.+)@([A-Z]{2,5})$/
const QUALITY_ORDER: Channel['quality'][] = ['4K', 'FHD', 'HD', 'SD']

/** Abas antigas que são um recorte por país (`LEGACY_TABS` no servidor). */
const TAB_COUNTRIES: Record<string, string[]> = { portugues: ['BR', 'PT'] }

/** País declarado do canal; vazio quando desconhecido. */
export function channelCountry(channel: Pick<Channel, 'country' | 'catalog'>): string {
  return (channel.country ?? channel.catalog?.country ?? '').trim().toUpperCase()
}

/**
 * Cards do servidor representados na lista. A paginação e os totais dele
 * contam cards inteiros, não as edições separadas aqui.
 */
export function serverCardCount(groups: ChannelGroup[]): number {
  return new Set(groups.map(group => group.server_key ?? group.key)).size
}

/** Um card por país. Card de um país só (o do servidor novo) volta intacto. */
export function splitByCountry(group: ChannelGroup): ChannelGroup[] {
  const editions = new Map<string, ChannelVariant[]>()
  for (const variant of group.variants ?? []) {
    const country = channelCountry(variant)
    editions.set(country, [...(editions.get(country) ?? []), variant])
  }
  if (editions.size <= 1) return [group]

  const base = EDITION_KEY.exec(group.key)?.[1] ?? group.key
  return [...editions].map(([country, members]) => {
    const suffix = country || (editions.has(HOME) ? UNKNOWN_EDITION : HOME)
    const first = members.find(variant => variant.id === group.primary?.id) ?? members[0]
    // No modo compacto só a primeira fonte do card traz as logos candidatas.
    const primary = { ...first, logo_candidates: first.logo_candidates ?? group.logo_candidates }
    const qualities = QUALITY_ORDER.filter(quality => members.some(variant => variant.quality === quality))
    return {
      ...group,
      key: suffix === HOME ? base : `${base}@${suffix}`,
      server_key: group.key,
      country,
      quality: qualities[0] ?? group.quality,
      qualities,
      variant_count: members.length,
      catalog: first.catalog,
      primary,
      variants: members.map(variant => (variant === first ? primary : variant)),
    }
  })
}

/**
 * Cards de uma página do servidor. Com país pedido, o servidor antigo devolve
 * o card misto (a edição pedida só vem na frente); as outras saem aqui.
 */
export function splitPage(groups: ChannelGroup[], filter: { country?: string; category?: string } = {}): ChannelGroup[] {
  const asked = filter.country?.trim().toUpperCase()
  const wanted = asked ? [asked === '__UNKNOWN__' ? '' : asked] : TAB_COUNTRIES[filter.category ?? '']
  return groups.flatMap(group => {
    const editions = splitByCountry(group)
    if (!wanted || editions.length === 1) return editions
    const kept = editions.filter(edition => wanted.includes(edition.country ?? ''))
    // O servidor antigo monta a aba por idioma: sem edição que case, mostra o card.
    return asked || kept.length > 0 ? kept : editions
  })
}

/** Chaves que podem achar um favorito, da exata para a de compatibilidade. */
function favoriteKeys({ key, channel }: FavoriteEntry): string[] {
  const edition = EDITION_KEY.exec(key)
  // O servidor antigo só conhece a chave sem país.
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
  const editions = favoriteKeys(entry).flatMap(key => (found[key] ? splitByCountry(found[key]) : []))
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

/**
 * Edição dona da programação em `/api/guide/now`. O servidor acha o programa
 * pela primeira fonte com guia; repetir o item nas outras edições mostraria a
 * grade brasileira no card americano.
 */
export function guideEdition(group: ChannelGroup): ChannelGroup {
  const editions = splitByCountry(group)
  const owner = group.variants?.find(variant => variant.tvg_id) ?? group.primary
  return editions.find(edition => edition.variants?.some(variant => variant.id === owner?.id)) ?? editions[0]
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
