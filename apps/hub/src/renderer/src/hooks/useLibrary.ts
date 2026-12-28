import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { fetchPreferences, savePreferences, saveProgress } from '@/api/client'
import type { PreferencesDocument } from '@/api/client'
import type { Channel, ChannelGroup } from '@/types'
import * as library from '@/lib/library'
import type { LibraryState, VodProgress } from '@/lib/library'
import { deferEffect } from '@/lib/deferEffect'

/** Espera após a última mudança antes de publicar no backend. */
export const LIBRARY_SYNC_DEBOUNCE_MS = 1500
/** Intervalo mínimo entre gravações do progresso no servidor durante a reprodução. */
export const PROGRESS_SYNC_INTERVAL_MS = 20_000
/** Servidor fora do ar: o progresso fica no aparelho e tenta de novo. */
export const PROGRESS_RETRY_MS = 60_000
/** Com a tela aberta, de quanto em quanto tempo busca o que outro aparelho viu. */
export const LIBRARY_POLL_MS = 60_000
const PROGRESS_BATCH = 200
/** O navegador limita a 64 KB o pedido que sobrevive ao fechamento da página. */
const PROGRESS_CLOSING_BATCH = 30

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
  /** Manda já ao servidor o que falta: ao pausar, sair do player ou fechar a página. */
  flushVodProgress?: () => void
  /** Busca agora o documento do servidor (depois de importar a biblioteca). */
  syncNow?: () => Promise<void>
  /** Todos os títulos com registro, assistidos inclusive (para o próximo episódio). */
  titleProgress?: Record<string, VodProgress>
}

/**
 * Estado da biblioteca pessoal, persistido no `localStorage` e, quando o
 * backend está pronto, sincronizado com `/api/preferences` para que Electron
 * e a PWA em outros aparelhos compartilhem favoritos e "continuar assistindo".
 * Backend antigo (sem a rota) ou sem token: segue só local, sem erro na UI.
 */
export function useLibrary(syncEnabled: boolean): LibraryApi {
  const [state, setState] = useState<LibraryState>(() => library.loadLibrary())
  // O estado de agora, fora do ciclo de render: fechar a página não espera por ele.
  const stateRef = useRef(state)
  const update = useCallback((change: (current: LibraryState) => LibraryState) => {
    stateRef.current = change(stateRef.current)
    setState(stateRef.current)
  }, [])
  // `updatedAt` do último documento que o servidor confirmou ou entregou.
  const syncedAtRef = useRef<number | null>(null)
  const disabledRef = useRef(false)
  // Incrementa a cada pull: reavalia o push mesmo sem mudança local.
  const [pullCount, setPullCount] = useState(0)
  // Nulo até o servidor dizer que conhece o progresso; `legacyRef` diz que não conhece.
  const knownProgress = useRef<library.ProgressKnowledge | null>(null)
  const legacyRef = useRef(false)
  const progressTimer = useRef<number | undefined>(undefined)
  const progressNotBefore = useRef(0)

  useEffect(() => { library.saveLibrary(state) }, [state])

  const pushProgress = useCallback((closing = false) => {
    window.clearTimeout(progressTimer.current)
    progressTimer.current = undefined
    const known = knownProgress.current
    if (!known) return
    const sent = library.pendingProgress(stateRef.current, known, closing ? PROGRESS_CLOSING_BATCH : PROGRESS_BATCH)
    const keys = Object.keys(sent)
    if (!keys.length) return
    progressNotBefore.current = Date.now() + PROGRESS_SYNC_INTERVAL_MS
    const records = Object.fromEntries(keys.map(key => [key, library.toRecord(sent[key])]))
    saveProgress(records, closing)
      .then(response => {
        if (!response.ok || !response.progress) throw new Error('progresso recusado')
        for (const key of keys) {
          const record = response.progress[key]
          if (record) known.records.set(key, record)
          else known.refused.set(key, sent[key].updatedAt)
        }
        update(current => library.settleProgress(current, sent, response.progress!))
      })
      .catch(() => { progressNotBefore.current = Date.now() + PROGRESS_RETRY_MS })
      // Reavalia o que sobrou, inclusive depois de uma falha.
      .finally(() => setPullCount(count => count + 1))
  }, [update])

  useEffect(() => {
    const known = knownProgress.current
    if (!syncEnabled || !known || progressTimer.current !== undefined) return
    if (!Object.keys(library.pendingProgress(state, known, 1)).length) return
    progressTimer.current = window.setTimeout(pushProgress, Math.max(0, progressNotBefore.current - Date.now()))
  }, [pullCount, pushProgress, state, syncEnabled])
  useEffect(() => () => window.clearTimeout(progressTimer.current), [])

  const flushVodProgress = useCallback(() => {
    library.saveLibrary(stateRef.current)
    pushProgress(true)
  }, [pushProgress])

  const adoptServer = useCallback((document: PreferencesDocument, revision?: string) => {
    const next = library.fromDocument(document)
    const wasModern = knownProgress.current !== null
    syncedAtRef.current = next.updatedAt
    legacyRef.current = !document.progress
    knownProgress.current = document.progress
      ? { records: new Map(Object.entries(document.progress)), refused: knownProgress.current?.refused ?? new Map() }
      : null
    update(current => {
      const adopted = next.updatedAt > current.updatedAt
        ? { ...current, workspace: next.workspace, history: next.history, updatedAt: next.updatedAt }
        : current
      // O progresso é mesclado por título, qualquer que seja a idade do documento.
      const records = Object.fromEntries(Object.entries(next.vodProgress).map(([key, entry]) => [key, library.toRecord(entry)]))
      let merged = library.mergeProgress(adopted, document.progress ?? records)
      // O servidor voltou para uma versão sem `progress`: ele recebe de novo o que perdeu.
      if (wasModern && legacyRef.current) merged = { ...merged, updatedAt: Math.max(Date.now(), merged.updatedAt + 1) }
      if (revision) return library.rebaseFavorites(merged, next.favorites, revision)
      return adopted === current ? merged : { ...merged, favorites: next.favorites, favoritesBase: undefined }
    })
  }, [update])

  const pull = useCallback(async () => {
    if (disabledRef.current) return
    try {
      const response = await fetchPreferences()
      if (!response.ok || !response.preferences) return
      // Servidor mais novo: adota. Mais velho (ou vazio, no 0): o efeito de
      // push publica o que este aparelho tem.
      adoptServer(response.preferences, response.revision)
      setPullCount(count => count + 1)
    } catch (error) {
      // `TypeError` é a rede que caiu: volta sozinha. O resto é recusa do servidor.
      if (!(error instanceof TypeError)) disabledRef.current = true
    }
  }, [adoptServer])

  useEffect(() => {
    if (!syncEnabled) return
    const cancel = deferEffect(pull)
    const onVisible = () => { if (document.visibilityState === 'visible') void pull() }
    document.addEventListener('visibilitychange', onVisible)
    const timer = window.setInterval(onVisible, LIBRARY_POLL_MS)
    return () => {
      cancel()
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [pull, syncEnabled])

  useEffect(() => {
    if (!syncEnabled || disabledRef.current) return
    const syncedAt = syncedAtRef.current
    if (syncedAt === null || state.updatedAt <= syncedAt) return
    const timer = window.setTimeout(() => {
      savePreferences(library.toDocument(state, legacyRef.current), state.favoritesBase?.revision)
        .then(response => {
          if (!response.ok) return
          const downgraded = !legacyRef.current && !response.preferences.progress
          if (response.saved && !downgraded) {
            syncedAtRef.current = state.updatedAt
            // A lista gravada é a deste envio; a de agora pode já ser outra.
            const { revision } = response
            if (revision) {
              const keys = state.favorites.map(entry => entry.key)
              update(current => ({ ...current, favoritesBase: { revision, keys } }))
            }
            return
          }
          adoptServer(response.preferences, response.revision)
          setPullCount(count => count + 1)
        })
        .catch(error => { if (!(error instanceof TypeError)) disabledRef.current = true })
    }, LIBRARY_SYNC_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [adoptServer, pullCount, state, syncEnabled, update])

  const keys = useMemo(() => library.favoriteKeys(state), [state])
  const favorites = useMemo(() => state.favorites.map(entry => entry.channel), [state.favorites])
  const continueWatching = useMemo(() => library.continueWatching(state), [state])

  const isFavorite = useCallback((group: ChannelGroup) => library.groupIsFavorite(keys, group), [keys])
  const toggleFavorite = useCallback((group: ChannelGroup) => update(current => library.toggleFavorite(current, group)), [update])
  const refreshFavorites = useCallback((resolved: Record<string, ChannelGroup>) => {
    update(current => library.refreshFavorites(current, resolved))
  }, [update])
  const importFavorites = useCallback((items: unknown[]) => {
    const result = library.importFavorites(stateRef.current, items)
    update(() => result.state)
    return result.imported
  }, [update])
  const pushHistory = useCallback((channel: Channel) => update(current => library.pushHistory(current, channel)), [update])
  const removeHistory = useCallback((id: string) => update(current => library.removeHistory(current, id)), [update])
  const clearHistory = useCallback(() => update(current => library.clearHistory(current)), [update])
  const vodProgressFor = useCallback((id: string) => library.resumePoint(state, id), [state])
  const saveVodProgress = useCallback((channel: Channel, position: number, duration: number) => {
    update(current => {
      const next = library.saveVodProgress(current, channel, position, duration)
      // O servidor antigo só aceita o documento inteiro, e só se for mais novo.
      return legacyRef.current && next !== current ? { ...next, updatedAt: Math.max(Date.now(), current.updatedAt + 1) } : next
    })
  }, [update])

  return {
    workspace: state.workspace,
    customize: patch => update(current => ({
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
    flushVodProgress,
    syncNow: pull,
    titleProgress: state.vodProgress,
  }
}
