export interface Channel {
  id: string
  title: string
  url: string
  logo: string
  group: string
  source: string
  quality: 'SD' | 'HD' | 'FHD' | '4K'
  tvg_id: string
}

export interface Category {
  slug: string
  title: string
  count: number
}

export interface ChannelsResponse {
  ok: boolean
  total: number
  offset: number
  limit: number
  channels: Channel[]
}

export interface CategoriesResponse {
  ok: boolean
  categories: Category[]
}

export interface PlayerState {
  channel: Channel | null
  isOpen: boolean
  mode: 'inline' | 'mpv'
}

declare global {
  interface Window {
    electron?: {
      mpvPlay: (url: string, title: string) => Promise<{ ok: boolean }>
      mpvCheck: () => Promise<{ available: boolean }>
      shellOpen: (url: string) => Promise<{ ok: boolean }>
      platform: string
    }
  }
}
