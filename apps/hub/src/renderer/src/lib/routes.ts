/**
 * Rotas do Hub em hash (`#/...`), a mesma URL no Electron, no PWA e no browser.
 *
 * Cada página tem a própria URL para que recarregar, voltar e compartilhar o
 * link caiam no mesmo lugar. Antes, `#/operations/debug` (gerado pelo próprio
 * menu) era lido de volta como "Operações" e as abas de Operações não tinham
 * URL nenhuma.
 */

export type OperationsTab = 'overview' | 'validate' | 'pipeline' | 'stats' | 'insights' | 'history' | 'kodi'

export const OPERATIONS_TABS: readonly OperationsTab[] = [
  'overview', 'validate', 'pipeline', 'stats', 'insights', 'history', 'kodi',
]

export const OPERATIONS_TAB_LABELS: Record<OperationsTab, string> = {
  overview: 'Visão geral',
  validate: 'Validar',
  pipeline: 'Pipeline',
  stats: 'Estatísticas',
  insights: 'Insights',
  history: 'Execuções',
  kodi: 'Kodi',
}

export const HUB_SLUG = '__hub__'
/** Ao vivo: o que está no ar agora (`#/live`). As categorias ficam em `#/live/<slug>`. */
export const LIVE_SLUG = '__live__'
export const CINEMA_SLUG = '__cinema__'
export const PLAYLISTS_SLUG = '__playlists__'
export const OPERATIONS_SLUG = '__operations__'
/** Slug antigo que abria Operações direto em Estatísticas. */
export const LEGACY_STATS_SLUG = '__stats__'

/** Páginas de sistema que vivem sob `#/operations/<página>`. */
const PERSONAL = ['guide', 'resume', 'list', 'addons', 'admin'] as const
const SYSTEM_PAGES = ['debug', 'settings', 'profile'] as const

export interface Route {
  slug: string
  tab: OperationsTab
}

function isOperationsTab(value: string | undefined): value is OperationsTab {
  return value !== undefined && (OPERATIONS_TABS as readonly string[]).includes(value)
}

export function parseRoute(hash: string): Route {
  const parts = hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent)
  const [head, sub] = parts
  if (PERSONAL.some(id => id === head)) return { slug: `__${head}__`, tab: 'overview' }
  if (head === 'cinema') return { slug: CINEMA_SLUG, tab: 'overview' }
  if (head === 'playlists') return { slug: PLAYLISTS_SLUG, tab: 'overview' }
  if (head === 'live') return { slug: sub || LIVE_SLUG, tab: 'overview' }
  if (head === 'operations') {
    if ((SYSTEM_PAGES as readonly string[]).includes(sub ?? '')) return { slug: `__${sub}__`, tab: 'overview' }
    return { slug: OPERATIONS_SLUG, tab: isOperationsTab(sub) ? sub : 'overview' }
  }
  return { slug: HUB_SLUG, tab: 'overview' }
}

export function routeHash(slug: string, tab: OperationsTab = 'overview'): string {
  for (const id of PERSONAL) if (slug === `__${id}__`) return `#/${id}`
  if (slug === HUB_SLUG) return '#/hub'
  if (slug === CINEMA_SLUG) return '#/cinema'
  if (slug === LIVE_SLUG) return '#/live'
  if (slug === PLAYLISTS_SLUG) return '#/playlists'
  if (slug === LEGACY_STATS_SLUG) return '#/operations/stats'
  if (slug === OPERATIONS_SLUG) return tab === 'overview' ? '#/operations' : `#/operations/${tab}`
  const system = slug.match(/^__(.+)__$/)?.[1]
  if (system && (SYSTEM_PAGES as readonly string[]).includes(system)) return `#/operations/${system}`
  return `#/live/${encodeURIComponent(slug)}`
}
