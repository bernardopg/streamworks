import { createContext, useContext } from 'react'
import type { Channel } from '@/types'

interface AppContextValue {
  favorites: Channel[]
  isFavorite: (id: string) => boolean
  toggleFavorite: (channel: Channel) => void
  history: Channel[]
  pushHistory: (channel: Channel) => void
  removeHistory: (id: string) => void
  clearHistory: () => void
  nowPlaying: Channel | null
  mpvAvailable: boolean
}

export const AppContext = createContext<AppContextValue>({
  favorites: [],
  isFavorite: () => false,
  toggleFavorite: () => { },
  history: [],
  pushHistory: () => { },
  removeHistory: () => { },
  clearHistory: () => { },
  nowPlaying: null,
  mpvAvailable: false,
})

export const useAppContext = () => useContext(AppContext)
