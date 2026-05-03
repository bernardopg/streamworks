import { createContext, useContext } from 'react'
import type { Channel } from '@/types'

interface AppContextValue {
  favorites: Channel[]
  isFavorite: (id: string) => boolean
  toggleFavorite: (channel: Channel) => void
  history: Channel[]
  pushHistory: (channel: Channel) => void
  nowPlaying: Channel | null
}

export const AppContext = createContext<AppContextValue>({
  favorites: [],
  isFavorite: () => false,
  toggleFavorite: () => {},
  history: [],
  pushHistory: () => {},
  nowPlaying: null,
})

export const useAppContext = () => useContext(AppContext)
