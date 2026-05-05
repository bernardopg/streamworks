import { createContext, useContext } from 'react'
import type { Channel } from '@/types'

interface AppContextValue {
  favorites: Channel[]
  isFavorite: (id: string) => boolean
  toggleFavorite: (channel: Channel) => void
  history: Channel[]
  pushHistory: (channel: Channel) => void
  nowPlaying: Channel | null
  mpvAvailable: boolean
}

export const AppContext = createContext<AppContextValue>({
  favorites: [],
  isFavorite: () => false,
  toggleFavorite: () => { },
  history: [],
  pushHistory: () => { },
  nowPlaying: null,
  mpvAvailable: false,
})

export const useAppContext = () => useContext(AppContext)
