import type { Channel, VodItem } from '@/types'

const TMDB_IMAGE = 'https://image.tmdb.org/t/p/'

export function tmdbImage(path: string | undefined, width: string): string {
  return path ? `${TMDB_IMAGE}${width}${path}` : ''
}

/** Título do catálogo VOD no formato que o player e a biblioteca usam. */
export function asChannel(item: VodItem, kind: 'movie' | 'episode' | 'recording'): Channel {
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
