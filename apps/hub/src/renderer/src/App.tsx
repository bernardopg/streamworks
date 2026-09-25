import { useState, useEffect, useCallback, useRef, useMemo } from 'react'
import { fetchBackendState, fetchCategories, fetchChannelGroups, fetchCategoryBrands } from '@/api/client'
import type { BackendStateResponse, Category, Channel, ChannelGroup, PlayerState } from '@/types'
import { channelToGroup } from '@/lib/groups'
import { AppContext } from '@/context/AppContext'
import { useFavorites } from '@/hooks/useFavorites'
import { useHistory } from '@/hooks/useHistory'
import Sidebar, { SYSTEM_SLUGS } from '@/components/Sidebar'
import CategoryRow from '@/components/CategoryRow'
import CategoryGrid from '@/components/CategoryGrid'
import EmptyState from '@/components/EmptyState'
import VideoPlayer from '@/components/VideoPlayer'
import SearchOverlay from '@/components/SearchOverlay'
import TitleBar from '@/components/TitleBar'
import OperationsPanel from '@/components/OperationsPanel'
import DebugPanel from '@/components/DebugPanel'
import SettingsPanel from '@/components/SettingsPanel'
import ProfilePanel from '@/components/ProfilePanel'
import HubPanel from '@/components/HubPanel'
import CinemaPanel from '@/components/CinemaPanel'
import { customCategorySlug, useSidebarPreferences } from '@/hooks/useSidebarPreferences'

interface CategoryData {
  category: Category
  groups: ChannelGroup[]
  countries: { country: string; count: number }[]
  loaded: boolean
}

const CATEGORY_ORDER = [
  'destaque', 'esportes', 'noticias', 'filmes-series',
  'infantil', 'musica', 'religiosos', 'oficiais',
  'latam', 'portugues', 'internacional', 'todos',
]

const VIRTUAL_FAVORITES: Category = { slug: '__favorites__', title: 'Meus Favoritos', count: 0 }
const VIRTUAL_HISTORY: Category = { slug: '__history__', title: 'Assistido Recentemente', count: 0 }

type BackendRefreshResult = 'ready' | 'retry' | 'incompatible' | 'aborted'
const CINEMA_SLUG = '__cinema__'

function categoryFromRoute(): string {
  const route = window.location.hash.replace(/^#\/?/, '').split('/').filter(Boolean)
  if (route[0] === 'cinema') return CINEMA_SLUG
  if (route[0] === 'live') return route[1] || 'destaque'
  if (route[0] === 'operations') return route[1] === 'stats' ? '__stats__' : '__operations__'
  return '__hub__'
}

function routeForCategory(slug: string): string {
  if (slug === CINEMA_SLUG) return '#/cinema'
  if (slug === '__hub__') return '#/hub'
  if (slug === '__operations__' || slug === '__stats__' || SYSTEM_SLUGS.includes(slug)) return `#/operations/${slug.replace(/^__|__$/g, '')}`
  return `#/live/${slug}`
}

function sortCategories(items: Category[]): Category[] {
  return [...items].sort((a, b) => {
    const ia = CATEGORY_ORDER.indexOf(a.slug)
    const ib = CATEGORY_ORDER.indexOf(b.slug)
    if (ia === -1 && ib === -1) return a.title.localeCompare(b.title, 'pt-BR')
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
  })
}

function waitForRetry(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.resolve()
  return new Promise(resolve => {
    const finish = () => {
      window.clearTimeout(timer)
      signal.removeEventListener('abort', finish)
      resolve()
    }
    const timer = window.setTimeout(finish, ms)
    signal.addEventListener('abort', finish, { once: true })
  })
}

export default function App() {
  const { favorites, isFavorite, toggle: toggleFavorite } = useFavorites()
  const { history, push: pushHistory, remove: removeHistory, clear: clearHistory } = useHistory()

  const [categories, setCategories] = useState<Category[]>([])
  const sidebarPreferences = useSidebarPreferences(categories)
  const [activeCategory, setActiveCategory] = useState<string>(() => categoryFromRoute())
  const [activeBrand, setActiveBrand] = useState<string | null>(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [fullBrands, setFullBrands] = useState<Record<string, { brand: string; count: number }[]>>({})
  const [categoryData, setCategoryData] = useState<Map<string, CategoryData>>(new Map())
  const [player, setPlayer] = useState<PlayerState>({ channel: null, isOpen: false, mode: 'inline' })
  const [searchOpen, setSearchOpen] = useState(false)
  const [backendReady, setBackendReady] = useState(false)
  const [backendBootstrapComplete, setBackendBootstrapComplete] = useState(false)
  const [backendState, setBackendState] = useState<BackendStateResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [mpvAvailable, setMpvAvailable] = useState(false)
  const requestedCategorySlugs = useRef<Set<string>>(new Set())
  const backendFailures = useRef(0)
  const backendRefreshInFlight = useRef<Promise<BackendRefreshResult> | null>(null)

  useEffect(() => {
    if (window.electron) {
      window.electron.mpvCheck()
        .then((r) => setMpvAvailable(r.available))
        .catch(() => setMpvAvailable(false))
    }
  }, [])

  const refreshBackendState = useCallback((signal?: AbortSignal): Promise<BackendRefreshResult> => {
    if (backendRefreshInFlight.current) return backendRefreshInFlight.current

    const request = (async (): Promise<BackendRefreshResult> => {
      try {
        const state = await fetchBackendState(signal)
        if (state.ok) {
          backendFailures.current = 0
          setBackendState(state)
          setBackendReady(true)
          setError(null)
          if (!window.electron) setMpvAvailable(Boolean(state.mpv_available))
          return 'ready'
        }
        return 'retry'
      } catch (err) {
        if (signal?.aborted || (err instanceof Error && err.name === 'AbortError')) {
          return 'aborted'
        }
        const message = err instanceof Error ? err.message : String(err)
        if (message.startsWith('Backend incompatível:')) {
          backendFailures.current = 3
          setBackendReady(false)
          setBackendState(null)
          setError(message)
          return 'incompatible'
        }
        backendFailures.current += 1
        if (backendFailures.current >= 3) {
          setBackendReady(false)
          setBackendState(null)
          setError('O backend parou de responder. O Electron tentará reiniciá-lo automaticamente; abra Operações ou Debug para acompanhar.')
        }
        return 'retry'
      }
    })()
    backendRefreshInFlight.current = request
    void request.finally(() => {
      if (backendRefreshInFlight.current === request) {
        backendRefreshInFlight.current = null
      }
    })
    return request
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const init = async () => {
      for (let i = 0; i < 12; i++) {
        try {
          const backend = await refreshBackendState(controller.signal)
          if (controller.signal.aborted) return
          if (backend === 'incompatible') {
            setBackendBootstrapComplete(true)
            return
          }
          if (backend === 'ready') {
            const res = await fetchCategories(controller.signal)
            if (controller.signal.aborted) return
            if (res.ok) {
              setCategories(sortCategories(res.categories))
              setBackendBootstrapComplete(true)
              return
            }
          }
        } catch (err) {
          if (controller.signal.aborted || (err instanceof Error && err.name === 'AbortError')) return
          const message = err instanceof Error ? err.message : String(err)
          if (message.startsWith('Backend incompatível:')) {
            setBackendReady(false)
            setBackendState(null)
            setError(message)
            setBackendBootstrapComplete(true)
            return
          }
          /* server starting */
        }
        const backoff = Math.min(2000, 300 * (1.5 ** i))
        const jitter = backoff * (0.85 + Math.random() * 0.3)
        await waitForRetry(jitter, controller.signal)
      }
      if (!controller.signal.aborted) {
        setError('Servidor IPTV indisponível. O Electron tentou iniciar o backend Python em 127.0.0.1:8472, mas não recebeu resposta.')
        setBackendBootstrapComplete(true)
      }
    }
    void init()
    return () => controller.abort()
  }, [refreshBackendState])

  useEffect(() => {
    if (!backendBootstrapComplete) return
    const controller = new AbortController()
    let timer: number | undefined
    let failures = 0

    const poll = async () => {
      const result = await refreshBackendState(controller.signal)
      if (controller.signal.aborted) return
      failures = result === 'ready' ? 0 : Math.min(failures + 1, 3)
      const delay = result === 'ready' ? 10000 : Math.min(60000, 10000 * (2 ** failures))
      timer = window.setTimeout(() => void poll(), delay)
    }

    timer = window.setTimeout(() => void poll(), 10000)
    return () => {
      controller.abort()
      if (timer !== undefined) window.clearTimeout(timer)
    }
  }, [backendBootstrapComplete, refreshBackendState])

  const loadCategory = useCallback(async (slug: string) => {
    if (slug.startsWith('__') || requestedCategorySlugs.current.has(slug)) return
    const cat = categories.find(c => c.slug === slug)
    if (!cat) return

    requestedCategorySlugs.current.add(slug)
    try {
      const res = await fetchChannelGroups({ category: slug, sort: 'country', limit: 60 })
      if (res.ok) {
        setCategoryData(prev => {
          const next = new Map(prev)
          next.set(slug, {
            category: cat,
            groups: res.groups,
            countries: res.countries ?? [],
            loaded: true,
          })
          return next
        })
      } else {
        requestedCategorySlugs.current.delete(slug)
      }
    } catch {
      requestedCategorySlugs.current.delete(slug)
    }
  }, [categories])

  useEffect(() => {
    if (!backendReady || categories.length === 0) return
    const timers = categories.map((cat, i) =>
      window.setTimeout(() => void loadCategory(cat.slug), i * 100)
    )
    return () => timers.forEach(timer => window.clearTimeout(timer))
  }, [backendReady, categories, loadCategory])

  useEffect(() => {
    if (!backendReady || activeCategory.startsWith('__')) return
    void loadCategory(activeCategory)
  }, [activeCategory, backendReady, loadCategory])

  // Lista COMPLETA de marcas da categoria focada (a sidebar usa isto em vez de
  // derivar só da 1ª página de grupos carregada).
  const loadCategoryBrands = useCallback((slug: string) => {
    if (!backendReady || fullBrands[slug] || !categories.some(category => category.slug === slug)) return
    let cancelled = false
    fetchCategoryBrands(slug)
      .then(res => { if (!cancelled && res.ok) setFullBrands(prev => ({ ...prev, [slug]: res.brands })) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [backendReady, categories, fullBrands])

  useEffect(() => {
    if (!backendReady || activeCategory.startsWith('__')) return
    const custom = sidebarPreferences.preferences.custom.find(item => customCategorySlug(item.id) === activeCategory)
    const slugs = custom?.sourceSlugs ?? [activeCategory]
    const cleanups = slugs.map(slug => loadCategoryBrands(slug))
    return () => cleanups.forEach(cleanup => cleanup?.())
  }, [activeCategory, backendReady, loadCategoryBrands, sidebarPreferences.preferences.custom])

  const openPlayer = useCallback((channel: Channel, mode: 'inline' | 'mpv' = 'inline', variants?: import('@/types').ChannelVariant[]) => {
    setPlayer({ channel, isOpen: true, mode, variants })
    pushHistory(channel)
  }, [pushHistory])

  const closePlayer = useCallback(() => {
    setPlayer(p => ({ ...p, isOpen: false, channel: null }))
  }, [])

  const switchPlayerMode = useCallback((mode: 'inline' | 'mpv') => {
    setPlayer(p => p.mode === mode ? p : { ...p, mode })
  }, [])

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      // Allow browser default when typing.
      const t = e.target
      if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement) return
      // If a modal or control already handled it, don't double-handle.
      if (e.defaultPrevented) return

      if (e.key === 'Escape') {
        if (player.isOpen) { closePlayer(); return }
        if (searchOpen) { setSearchOpen(false); return }
      }
      if (e.key === '/' && !player.isOpen && !searchOpen) {
        e.preventDefault()
        setSearchOpen(true)
      }
      if ((e.key === 'k' || e.key === 'K') && (e.ctrlKey || e.metaKey) && !player.isOpen && !searchOpen) {
        e.preventDefault()
        setSearchOpen(true)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [player.isOpen, searchOpen, closePlayer])

  const customCategoryData = useMemo(() => {
    const map = new Map<string, CategoryData>()
    for (const custom of sidebarPreferences.preferences.custom) {
      const slug = customCategorySlug(custom.id)
      const sourceData = custom.sourceSlugs.map(source => categoryData.get(source))
      const groups = new Map<string, ChannelGroup>()
      for (const data of sourceData) for (const group of data?.groups ?? []) groups.set(group.key, group)
      const category = sidebarPreferences.allCategories.find(item => item.slug === slug)
      if (category) {
        const countryCounts = new Map<string, number>()
        for (const data of sourceData) {
          for (const entry of data?.countries ?? []) {
            countryCounts.set(entry.country, (countryCounts.get(entry.country) ?? 0) + entry.count)
          }
        }
        map.set(slug, {
          category,
          groups: [...groups.values()],
          countries: [...countryCounts].map(([country, count]) => ({ country, count })),
          loaded: sourceData.every(Boolean) && sourceData.every(data => data?.loaded),
        })
      }
    }
    return map
  }, [categoryData, sidebarPreferences.allCategories, sidebarPreferences.preferences.custom])

  const activeData = categoryData.get(activeCategory) ?? customCategoryData.get(activeCategory)
  const showFocusedSkeleton = backendReady
    && !activeCategory.startsWith('__')
    && activeCategory !== 'destaque'
    && !activeData?.loaded
  const showFocusedEmpty = backendReady
    && !activeCategory.startsWith('__')
    && activeCategory !== 'destaque'
    && activeData?.loaded
    && activeData.groups.length === 0

  // Marcas (emissoras) por categoria, derivadas dos grupos já carregados.
  // Ex: esportes -> [{brand:'ESPN', count:6}, {brand:'PREMIERE', count:5}, ...]
  const brandsByCategory = useMemo(() => {
    const map: Record<string, { brand: string; count: number; kind?: 'sport' | 'brand' }[]> = {}
    for (const category of categories) {
      const slug = category.slug
      const data = categoryData.get(slug)
      // Lista completa do backend tem prioridade; senão deriva da 1ª página.
      if (fullBrands[slug]) { map[slug] = fullBrands[slug]; continue }
      const counts = new Map<string, number>()
      for (const g of data?.groups ?? []) counts.set(g.brand, (counts.get(g.brand) ?? 0) + 1)
      map[slug] = [...counts.entries()]
        .map(([brand, count]) => ({ brand, count }))
        .sort((a, b) => b.count - a.count || a.brand.localeCompare(b.brand, 'pt-BR'))
    }
    for (const custom of sidebarPreferences.preferences.custom) {
      const counts = new Map<string, number>()
      const kinds = new Map<string, 'sport' | 'brand'>()
      for (const source of custom.sourceSlugs) {
        for (const entry of map[source] ?? []) {
          counts.set(entry.brand, (counts.get(entry.brand) ?? 0) + entry.count)
          if (entry.kind) kinds.set(entry.brand, entry.kind)
        }
      }
      // Modalidades primeiro, como no backend; dentro de cada tipo, por contagem.
      map[customCategorySlug(custom.id)] = [...counts.entries()]
        .map(([brand, count]) => ({ brand, count, kind: kinds.get(brand) }))
        .sort((a, b) => Number(b.kind === 'sport') - Number(a.kind === 'sport')
          || b.count - a.count || a.brand.localeCompare(b.brand, 'pt-BR'))
    }
    return map
  }, [categories, categoryData, fullBrands, sidebarPreferences.preferences.custom])

  const selectCategory = useCallback((slug: string) => {
    setActiveCategory(slug)
    setActiveBrand(null)
    setSidebarOpen(false)
    const route = routeForCategory(slug)
    if (window.location.hash !== route) window.history.pushState(null, '', route)
  }, [])

  useEffect(() => {
    const syncRoute = () => {
      setActiveCategory(categoryFromRoute())
      setActiveBrand(null)
      setSidebarOpen(false)
    }
    window.addEventListener('hashchange', syncRoute)
    window.addEventListener('popstate', syncRoute)
    return () => {
      window.removeEventListener('hashchange', syncRoute)
      window.removeEventListener('popstate', syncRoute)
    }
  }, [])

  const selectBrand = useCallback((slug: string, brand: string) => {
    setActiveCategory(slug)
    setActiveBrand(prev => (prev === brand ? null : brand))
    setSidebarOpen(false)
  }, [])

  const refreshCatalog = useCallback(() => {
    requestedCategorySlugs.current.clear()
    setCategoryData(new Map())
    setFullBrands({})
    void fetchCategories().then(res => {
      if (!res.ok) return
      setCategories(sortCategories(res.categories))
      void refreshBackendState()
    }).catch(() => {})
  }, [refreshBackendState])

  const allSidebarCategories = [
    ...(favorites.length > 0 ? [{ ...VIRTUAL_FAVORITES, count: favorites.length }] : []),
    ...(history.length > 0 ? [{ ...VIRTUAL_HISTORY, count: history.length }] : []),
    ...sidebarPreferences.visibleCategories,
  ]

  return (
    <AppContext.Provider value={{
      favorites,
      isFavorite,
      toggleFavorite,
      history,
      pushHistory,
      removeHistory,
      clearHistory,
      nowPlaying: player.channel,
      mpvAvailable,
    }}>
      <div className="px-safe relative flex h-full min-h-[var(--shell-height)] flex-col overflow-hidden bg-[#07070D] text-ink-100">
        <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(180deg,rgba(124,58,237,0.10),transparent_22%),linear-gradient(90deg,rgba(255,255,255,0.025)_1px,transparent_1px),linear-gradient(180deg,rgba(255,255,255,0.018)_1px,transparent_1px)] bg-[length:auto,44px_44px,44px_44px]" />
        <TitleBar
          nowPlaying={player.channel}
          onSearch={() => setSearchOpen(true)}
          onToggleSidebar={() => setSidebarOpen(o => !o)}
        />

        <div className="relative flex min-h-0 flex-1 overflow-hidden">
          {/* Overlay para fechar o drawer em janelas estreitas */}
          {sidebarOpen && (
            <button
              onClick={() => setSidebarOpen(false)}
              aria-label="Fechar menu lateral"
              className="absolute inset-0 z-30 bg-black/60 backdrop-blur-sm ipadLandscape:hidden"
            />
          )}
          <div className={`absolute inset-y-0 left-0 z-40 transition-transform duration-200 ipadLandscape:static ipadLandscape:z-auto ipadLandscape:translate-x-0 ${
            sidebarOpen ? 'translate-x-0' : '-translate-x-full'
          }`}>
            <Sidebar
              categories={allSidebarCategories}
              activeCategory={activeCategory}
              activeBrand={activeBrand}
              brandsByCategory={brandsByCategory}
              onSelectCategory={selectCategory}
              onSelectBrand={selectBrand}
              onExpandCategory={slug => {
                const custom = sidebarPreferences.preferences.custom.find(item => customCategorySlug(item.id) === slug)
                for (const source of custom?.sourceSlugs ?? [slug]) loadCategoryBrands(source)
              }}
              onSearch={() => { setSearchOpen(true); setSidebarOpen(false) }}
              onClearHistory={clearHistory}
              nowPlaying={player.channel}
            />
          </div>

          <main className="min-w-0 flex-1 overflow-y-auto overflow-x-hidden scroll-smooth bg-black/[0.10]" aria-label="Biblioteca IPTV" data-route={activeCategory === CINEMA_SLUG ? 'cinema' : 'live'} aria-busy={!backendReady || showFocusedSkeleton}>
            {activeCategory === '__hub__' ? (
              <HubPanel
                backendReady={backendReady}
                backendState={backendState}
                onNavigate={selectCategory}
              />
            ) : activeCategory === CINEMA_SLUG ? (
              <CinemaPanel onPlay={openPlayer} />
            ) : activeCategory === '__operations__' || activeCategory === '__stats__' ? (
              // Estatísticas virou aba de Operações; o slug antigo abre direto nela.
              <OperationsPanel
                key={activeCategory}
                initialTab={activeCategory === '__stats__' ? 'stats' : undefined}
                categories={categories}
                backendState={backendState}
                backendReady={backendReady}
                backendError={error}
                mpvAvailable={mpvAvailable}
                onPlaylistUpdated={refreshCatalog}
              />
            ) : SYSTEM_SLUGS.includes(activeCategory) ? (
              <>
                {activeCategory === '__debug__' && <DebugPanel />}
                {activeCategory === '__settings__' && <SettingsPanel backendReady={backendReady} />}
                {activeCategory === '__profile__' && (
                  <ProfilePanel
                    sidebarCategories={sidebarPreferences.allCategories}
                    sourceCategories={categories}
                    hiddenSidebarCategories={sidebarPreferences.preferences.hidden}
                    customSidebarCategories={sidebarPreferences.preferences.custom}
                    onSidebarVisibilityChange={sidebarPreferences.setVisible}
                    onMoveSidebarCategory={sidebarPreferences.move}
                    onAddSidebarCategory={sidebarPreferences.addCustom}
                    onRemoveSidebarCategory={sidebarPreferences.removeCustom}
                    onRenameSidebarCategory={sidebarPreferences.rename}
                  />
                )}
              </>
            ) : error ? (
              <BackendUnavailableState
                message={error}
                onRetry={() => void refreshBackendState()}
                onOperations={() => selectCategory('__operations__')}
              />
            ) : !backendReady ? (
              <LoadingState />
            ) : (
              <>
                <div className="space-y-7 px-[var(--page-pad)] py-5 sm:py-6 desktop:space-y-9 desktop:py-7">
                  {/* Favoritos (virtual row) */}
                  {favorites.length > 0 && activeCategory === '__favorites__' && (
                    <CategoryRow
                      category={{ ...VIRTUAL_FAVORITES, count: favorites.length }}
                      groups={favorites.map(channelToGroup)}
                      onPlay={openPlayer}
                      isActive={activeCategory === '__favorites__'}
                    />
                  )}
                  {favorites.length === 0 && activeCategory === '__favorites__' && (
                    <EmptyState
                      icon="♥"
                      title="Nenhum favorito ainda"
                      message="Clique no coração de um canal para salvá-lo aqui e ter acesso rápido depois."
                      actionLabel="Explorar canais"
                      onAction={() => selectCategory('destaque')}
                    />
                  )}

                  {/* Histórico (virtual row) */}
                  {history.length > 0 && activeCategory === '__history__' && (
                    <CategoryRow
                      category={{ ...VIRTUAL_HISTORY, count: history.length }}
                      groups={history.map(channelToGroup)}
                      onPlay={openPlayer}
                      isActive={activeCategory === '__history__'}
                    />
                  )}
                  {history.length === 0 && activeCategory === '__history__' && (
                    <EmptyState
                      icon="↺"
                      title="Nada assistido ainda"
                      message="Os canais que você abrir aparecem aqui para você retomar de onde parou."
                      actionLabel="Explorar canais"
                      onAction={() => selectCategory('destaque')}
                    />
                  )}

                  {/* Categoria focada: favoritos primeiro, depois países em ordem alfabética. */}
                  {!activeCategory.startsWith('__') && activeData?.loaded && activeData.groups.length > 0 && (
                    <CategoryGrid
                      key={activeData.category.slug}
                      category={activeData.category}
                      groups={activeData.groups}
                      countries={activeData.countries}
                      brandFilter={activeBrand}
                      onPlay={openPlayer}
                      onClearBrand={() => setActiveBrand(null)}
                      onSelectBrand={brand => setActiveBrand(brand)}
                    />
                  )}

                  {showFocusedSkeleton && <FocusedCategorySkeleton />}
                  {showFocusedEmpty && (
                    <EmptyCategoryState
                      title="Nada carregado nesta seção"
                      message="O backend respondeu, mas esta categoria não tem canais filtrados agora. Tente buscar pelo nome do canal ou rode uma atualização da biblioteca."
                      onSearch={() => setSearchOpen(true)}
                    />
                  )}
                </div>
              </>
            )}
          </main>
        </div>

        {player.isOpen && player.channel && (
          <VideoPlayer
            channel={player.channel}
            mode={player.mode}
            variants={player.variants}
            onClose={closePlayer}
            onSwitchMode={switchPlayerMode}
            onPlay={openPlayer}
          />
        )}

        {searchOpen && (
          <SearchOverlay
            onClose={() => setSearchOpen(false)}
            onPlay={openPlayer}
          />
        )}
      </div>
    </AppContext.Provider>
  )
}

function LoadingState() {
  return (
    <div className="flex flex-col">
      <div className="skeleton h-[var(--hero-min)] w-full" />
      <div className="mx-[var(--page-pad)] -mt-7 h-24 rounded-2xl border border-violet-500/10 bg-bg-surface/70 backdrop-blur-xl sm:h-28" />
      <div className="space-y-7 px-[var(--page-pad)] py-5 sm:space-y-8 sm:py-6">
        {[1, 2, 3].map(i => (
          <div key={i}>
            <div className="skeleton h-4 w-36 rounded mb-4" />
            <div className="flex gap-4">
              {[1, 2, 3, 4, 5, 6].map(j => (
                <div key={j} className="skeleton h-36 w-[var(--card-min)] flex-shrink-0 rounded-xl" />
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function BackendUnavailableState({ message, onRetry, onOperations }: {
  message: string
  onRetry: () => void
  onOperations: () => void
}) {
  return (
    <div className="flex min-h-full flex-col items-center justify-center bg-bg-base px-6 py-12 text-ink-400">
      <div className="mb-4 text-5xl opacity-40">⚠</div>
      <div className="mb-2 text-lg font-semibold text-ink-200">Backend indisponível</div>
      <div className="max-w-md text-center text-sm leading-relaxed">{message}</div>
      <div className="mt-4 rounded-xl border border-violet-500/15 bg-bg-elevated px-4 py-3 text-xs text-ink-500">
        Diagnóstico manual: <span className="font-mono text-violet-300">python3 src/control_room_server.py --host 127.0.0.1 --port 8472</span>
      </div>
      <div className="mt-6 flex flex-wrap justify-center gap-2">
        <button onClick={onOperations} className="btn-ghost">Abrir Operações</button>
        <button onClick={onRetry} className="btn-ghost">Tentar novamente</button>
      </div>
    </div>
  )
}

function FocusedCategorySkeleton() {
  return (
    <div className="animate-fade-in rounded-2xl border border-violet-500/10 bg-bg-surface/50 p-4">
      <div className="skeleton mb-4 h-4 w-44 rounded" />
      <div className="flex gap-4 overflow-hidden">
        {[1, 2, 3, 4, 5].map(i => (
          <div key={i} className="skeleton h-44 w-[var(--card-min)] flex-shrink-0 rounded-xl" />
        ))}
      </div>
    </div>
  )
}

function EmptyCategoryState({ title, message, onSearch }: { title: string; message: string; onSearch: () => void }) {
  return (
    <div className="animate-fade-in rounded-2xl border border-violet-500/10 bg-bg-surface/60 px-[var(--page-pad)] py-10 text-center sm:py-12">
      <div className="mb-3 text-4xl opacity-40">◎</div>
      <h2 className="mb-2 text-base font-bold text-ink-200">{title}</h2>
      <p className="mx-auto max-w-lg text-sm leading-relaxed text-ink-500">{message}</p>
      <button onClick={onSearch} className="btn-ghost mt-6 text-sm">
        Buscar canais
      </button>
    </div>
  )
}
