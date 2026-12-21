import type { AddonItem } from '@/api/client'
import type { VodItem, VodSeries } from '@/types'

export const pages = {
  __hub__: 'Início', __search__: 'Buscar', __live__: 'TV ao vivo', __guide__: 'Guia',
  __cinema__: 'Cinema', esportes: 'Esportes', radio: 'Rádio', infantil: 'Infantil',
  __favorites__: 'Favoritos', __resume__: 'Continuar assistindo', __list__: 'Minha lista',
  __history__: 'Histórico', __playlists__: 'Playlists', __addons__: 'Addons',
}
export type Destination = keyof typeof pages
export const destinations = Object.keys(pages) as Destination[]
export const defaults: Destination[] = ['__hub__', '__live__', '__cinema__', '__search__']
export const groups: Record<string, Destination[]> = {
  Principal: ['__hub__', '__search__'],
  Explorar: ['__live__', '__guide__', '__cinema__', 'esportes', 'radio', 'infantil'],
  Biblioteca: ['__favorites__', '__resume__', '__list__', '__history__'],
  Fontes: ['__playlists__', '__addons__'],
}
export type Saved = { kind: 'addon'; item: AddonItem } | { kind: 'movie'; item: VodItem } | { kind: 'series'; item: VodSeries }
export interface Workspace {
  categories?: import('@/hooks/useSidebarPreferences').StoredPreferences
  order?: Destination[]
  hidden?: Destination[]
  tabs?: Destination[]
  home?: Destination
  pins?: string[]
  saved?: Saved[]
}
export function identity(entry: Saved) {
  const type = entry.kind === 'addon' ? entry.item.type : entry.kind
  const id = entry.kind === 'addon' ? entry.item.id : entry.item.meta?.imdb_id
  if (id && /^tt\d+$/.test(id)) return JSON.stringify([type, id])
  return JSON.stringify([type, entry.kind === 'addon' ? entry.item.addon : 'local', entry.item.id])
}

export function workspace(raw?: Workspace): Workspace {
  if (!raw || typeof raw !== 'object') return {}
  const valid = (values?: Destination[]) => Array.isArray(values) ? [...new Set(values.filter(v => destinations.includes(v)))] : []
  const order = valid(raw.order)
  const tabs = valid(raw.tabs)
  const saved = Array.isArray(raw.saved) ? raw.saved.filter(v => typeof v?.item?.id === 'string' &&
    (v.kind === 'addon' ? typeof v.item.name === 'string' && typeof v.item.type === 'string' :
      (v.kind === 'movie' || v.kind === 'series') && typeof v.item.title === 'string' &&
      (v.kind !== 'movie' || typeof v.item.url === 'string'))).slice(0, 100) : []
  return {
    categories: raw.categories,
    order: [...order, ...destinations.filter(v => !order.includes(v))],
    tabs: tabs.length === 4 ? tabs : defaults,
    hidden: valid(raw.hidden),
    home: raw.home && destinations.includes(raw.home) && raw.home !== '__search__' ? raw.home : '__hub__',
    pins: Array.isArray(raw.pins) ? raw.pins.filter(v => typeof v === 'string' && !v.startsWith('__')) : [],
    saved,
  }
}
