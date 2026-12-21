import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { fetchPreferences, savePreferences } from '@/api/client'
import type { Channel, ChannelGroup } from '@/types'
import * as library from '@/lib/library'
import type { LibraryState, VodProgress } from '@/lib/library'
import { deferEffect } from '@/lib/deferEffect'

/** Espera após a última mudança antes de publicar no backend. */
export const LIBRARY_SYNC_DEBOUNCE_MS = 1500

export interface LibraryApi {
  workspace?: library.LibraryState['workspace']
  customize?: (patch: NonNullable<library.LibraryState['workspace']>) => void
  favorites: Channel[]
  favoriteEntries: library.FavoriteEntry[]
  isFavorite: (group: ChannelGroup) => boolean
  toggleFavorite: (group: ChannelGroup) => void
  refreshFavorites: (resolved: Record<string, ChannelGroup>) => void
  importFavorites: (items: unknown[]) => number
  history: Channel[]
  pushHistory: (channel: Channel) => void
  removeHistory: (id: string) => void
  clearHistory: () => void
  continueWatching: VodProgress[]
  vodProgressFor: (id: string) => VodProgress | undefined
  saveVodProgress: (channel: Channel, position: number, duration: number) => void
}

/**
 * Estado da biblioteca pessoal, persistido no `localStorage` e, quando o
 * backend está pronto, sincronizado com `/api/preferences` para que Electron
 * e a PWA em outros aparelhos compartilhem favoritos e "continuar assistindo".
 * Backend antigo (sem a rota) ou sem token: segue só local, sem erro na UI.
 */
export function useLibrary(syncEnabled: boolean): LibraryApi {
  const [state, setState] = useState<LibraryState>(() => library.loadLibrary())
  // `updatedAt` do último documento que o servidor confirmou ou entregou.
  const syncedAtRef = useRef<number | null>(null)
  const disabledRef = useRef(false)
  // Incrementa a cada pull: reavalia o push mesmo sem mudança local.
  const [pullCount, setPullCount] = useState(0)

  useEffect(() => { library.saveLibrary(state) }, [state])

  const adoptServer = useCallback((document: Parameters<typeof library.fromDocument>[0]) => {
    const next = library.fromDocument(document)
    syncedAtRef.current = next.updatedAt
    setState(current => (next.updatedAt > current.updatedAt ? next : current))
  }, [])

  const pull = useCallback(async () => {
    if (disabledRef.current) return
    try {
      const response = await fetchPreferences()
      if (!response.ok || !response.preferences) return
      // Servidor mais novo: adota. Mais velho (ou vazio, no 0): o efeito de
      // push publica o que este aparelho tem.
      adoptServer(response.preferences)
      setPullCount(count => count + 1)
    } catch {
      disabledRef.current = true
    }
  }, [adoptServer])

  useEffect(() => {
    if (!syncEnabled) return
    const cancel = deferEffect(pull)
    const onVisible = () => { if (document.visibilityState === 'visible') void pull() }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancel()
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [pull, syncEnabled])

  useEffect(() => {
    if (!syncEnabled || disabledRef.current) return
    const syncedAt = syncedAtRef.current
    if (syncedAt === null || state.updatedAt <= syncedAt) return
    const timer = window.setTimeout(() => {
      savePreferences(library.toDocument(state))
        .then(response => {
          if (!response.ok) return
          if (response.saved) syncedAtRef.current = state.updatedAt
          else adoptServer(response.preferences)
        })
        .catch(() => { disabledRef.current = true })
    }, LIBRARY_SYNC_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [adoptServer, pullCount, state, syncEnabled])

  const keys = useMemo(() => library.favoriteKeys(state), [state])
  const favorites = useMemo(() => state.favorites.map(entry => entry.channel), [state.favorites])
  const continueWatching = useMemo(() => library.continueWatching(state), [state])

  const isFavorite = useCallback((group: ChannelGroup) => library.groupIsFavorite(keys, group), [keys])
  const toggleFavorite = useCallback((group: ChannelGroup) => setState(current => library.toggleFavorite(current, group)), [])
  const refreshFavorites = useCallback((resolved: Record<string, ChannelGroup>) => {
    setState(current => library.refreshFavorites(current, resolved))
  }, [])
  const importFavorites = useCallback((items: unknown[]) => {
    const result = library.importFavorites(state, items)
    setState(result.state)
    return result.imported
  }, [state])
  const pushHistory = useCallback((channel: Channel) => setState(current => library.pushHistory(current, channel)), [])
  const removeHistory = useCallback((id: string) => setState(current => library.removeHistory(current, id)), [])
  const clearHistory = useCallback(() => setState(current => library.clearHistory(current)), [])
  const vodProgressFor = useCallback((id: string) => state.vodProgress[id], [state.vodProgress])
  const saveVodProgress = useCallback((channel: Channel, position: number, duration: number) => {
    setState(current => library.saveVodProgress(current, channel, position, duration))
  }, [])

  return {
    workspace: state.workspace,
    customize: patch => setState(current => ({
      ...current, workspace: { ...current.workspace, ...patch }, updatedAt: Math.max(Date.now(), current.updatedAt + 1),
    })),
    favorites,
    favoriteEntries: state.favorites,
    isFavorite,
    toggleFavorite,
    refreshFavorites,
    importFavorites,
    history: state.history,
    pushHistory,
    removeHistory,
    clearHistory,
    continueWatching,
    vodProgressFor,
    saveVodProgress,
  }
}
