// ADD-23: seções do Cinema (Animes, Doramas, Novelas, Novelinhas, Desenhos).
// Quem classifica é o servidor (`cinema_sections.py`): as fileiras de addon
// chegam com `section` e o resumo do VOD lista as seções com títulos. Aqui só
// se junta o que as duas respostas dizem, na ordem que o servidor definiu.

import { fetchAddonCatalog, fetchVodMovies, fetchVodSeries, listImage } from '@/api/client'
import type { AddonCatalogRow } from '@/api/client'
import { tmdbImage } from '@/lib/vod'

/** Seção como `/api/addons/catalogs` a anuncia: quantas fileiras ela tem. */
export interface AddonSection {
  id: string
  label: string
  description: string
  rows: number
}

/** Seção como `/api/vod/summary` a anuncia: quantos títulos do catálogo próprio. */
export interface VodSection {
  id: string
  label: string
  description: string
  movies: number
  series: number
}

export interface CinemaSection {
  id: string
  label: string
  description: string
  /** Fileiras de addon desta seção. */
  rows: number
  /** Filmes e séries do catálogo próprio nesta seção. */
  movies: number
  series: number
}

/** Ordem fixa das seções conhecidas; uma nova, vinda do servidor, entra no fim. */
const ORDER = ['anime', 'dorama', 'novela', 'novelinha', 'desenho']

function rank(id: string): number {
  const index = ORDER.indexOf(id)
  return index === -1 ? ORDER.length : index
}

/** Junta as seções dos addons e do catálogo próprio; some a que não tem nada. */
export function mergeSections(addons: AddonSection[] = [], vod: VodSection[] = []): CinemaSection[] {
  const found = new Map<string, CinemaSection>()
  for (const section of addons) {
    found.set(section.id, { id: section.id, label: section.label, description: section.description, rows: section.rows, movies: 0, series: 0 })
  }
  for (const section of vod) {
    const known = found.get(section.id)
    found.set(section.id, {
      id: section.id,
      label: section.label,
      description: section.description,
      rows: known?.rows ?? 0,
      movies: section.movies,
      series: section.series,
    })
  }
  return [...found.values()]
    .filter(section => section.rows + section.movies + section.series > 0)
    // `sort` é estável: seções desconhecidas ficam na ordem em que chegaram.
    .sort((a, b) => rank(a.id) - rank(b.id))
}

function plural(count: number, one: string, many: string): string {
  const value = new Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 1 }).format(count)
  return `${value} ${count === 1 ? one : many}`
}

/** "3,5 mil títulos · 2 fileiras": o que há na seção, sem a parte vazia. */
export function sectionSummary(section: CinemaSection): string {
  const titles = section.movies + section.series
  return [
    titles > 0 ? plural(titles, 'título', 'títulos') : '',
    section.rows > 0 ? plural(section.rows, 'fileira', 'fileiras') : '',
  ].filter(Boolean).join(' · ')
}

const COVERS = 4

/**
 * Capas para o cartão de uma seção: primeiro as do catálogo próprio (séries
 * antes de filmes, que é onde as seções têm mais títulos), depois as da
 * primeira fileira de addon. Uma fonte que falha só deixa de contribuir.
 */
export async function loadSectionCovers(
  section: CinemaSection,
  row?: Pick<AddonCatalogRow, 'addon' | 'type' | 'id'>,
  onPreview?: (items: (import('@/types').VodItem | import('@/types').VodSeries)[]) => void,
): Promise<string[]> {
  const covers: string[] = []
  const add = (src: string) => { if (src && !covers.includes(src)) covers.push(src) }
  if (section.movies + section.series > 0) {
    const options = { section: section.id, limit: 12 }
    const page = await (section.series > 0 ? fetchVodSeries(options) : fetchVodMovies(options)).catch(() => null)
    if (page?.items.length) onPreview?.(page.items)
    for (const item of page?.items ?? []) {
      // Logo em http é barrado pela CSP do Hub; a capa do TMDB é sempre https.
      add(item.meta?.poster_path ? tmdbImage(item.meta.poster_path, 'w342') : item.logo.startsWith('https://') ? item.logo : '')
    }
  }
  if (covers.length < COVERS && row) {
    const page = await fetchAddonCatalog(row).catch(() => null)
    for (const item of page?.items ?? []) add(listImage(item.poster))
  }
  return covers.slice(0, COVERS)
}
