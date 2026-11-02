import { vi } from 'vitest'
import type { AppContextValue } from '@/context/AppContext'

/** Contexto completo para testes; cada teste sobrescreve só o que usa. */
export function makeAppContext(overrides: Partial<AppContextValue> = {}): AppContextValue {
  return {
    favorites: [],
    favoriteEntries: [],
    isFavorite: vi.fn().mockReturnValue(false),
    toggleFavorite: vi.fn(),
    refreshFavorites: vi.fn(),
    importFavorites: vi.fn().mockReturnValue(0),
    history: [],
    pushHistory: vi.fn(),
    removeHistory: vi.fn(),
    clearHistory: vi.fn(),
    continueWatching: [],
    vodProgressFor: vi.fn(),
    saveVodProgress: vi.fn(),
    nowPlaying: null,
    mpvAvailable: true,
    ...overrides,
  }
}
