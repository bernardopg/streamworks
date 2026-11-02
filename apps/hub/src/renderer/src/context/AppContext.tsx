import { createContext, useContext } from 'react'
import type { Channel } from '@/types'
import type { LibraryApi } from '@/hooks/useLibrary'

export interface AppContextValue extends LibraryApi {
  nowPlaying: Channel | null
  mpvAvailable: boolean
}

export const AppContext = createContext<AppContextValue>({
  favorites: [],
  favoriteEntries: [],
  isFavorite: () => false,
  toggleFavorite: () => { },
  refreshFavorites: () => { },
  importFavorites: () => 0,
  history: [],
  pushHistory: () => { },
  removeHistory: () => { },
  clearHistory: () => { },
  continueWatching: [],
  vodProgressFor: () => undefined,
  saveVodProgress: () => { },
  nowPlaying: null,
  mpvAvailable: false,
})

export const useAppContext = () => useContext(AppContext)
