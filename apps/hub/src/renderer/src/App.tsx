import { Administration, SavedPage } from '@/components/LibraryPages'
import { ResumeRow } from '@/components/CinemaPanel'
import { loadLibrary } from '@/lib/library'
import { lazy, Suspense, useState, useEffect, useCallback, useRef, useMemo } from 'react'
import { AlertTriangle, CircleDashed, Heart, History } from 'lucide-react'
import { fetchBackendState, fetchCategories, fetchChannelGroups, fetchCategoryBrands } from '@/api/client'
import type { BackendStateResponse, CategoriesResponse, Category, Channel, ChannelGroup, ChannelVariant, PlayerState } from '@/types'
import { channelToGroup } from '@/lib/groups'
import { AppContext } from '@/context/AppContext'
import type { AppContextValue } from '@/context/AppContext'
import { useLibrary } from '@/hooks/useLibrary'
import { catalogSignature, useCatalogWatch } from '@/hooks/useCatalogWatch'
import { useFavoriteGroups } from '@/hooks/useFavoriteGroups'
import Sidebar, { SYSTEM_SLUGS } from '@/components/Sidebar'
import CategoryRow from '@/components/CategoryRow'
import CategoryGrid from '@/components/CategoryGrid'
import EmptyState from '@/components/EmptyState'
import VideoPlayer from '@/components/VideoPlayer'
import SearchOverlay from '@/components/SearchOverlay'
import TitleBar from '@/components/TitleBar'
import MobileTabBar from '@/components/MobileTabBar'
import HubPanel from '@/components/HubPanel'
import LivePanel from '@/components/LivePanel'
import CinemaPanel from '@/components/CinemaPanel'
import { customCategorySlug, useSidebarPreferences } from '@/hooks/useSidebarPreferences'
import { deferEffect } from '@/lib/deferEffect'
import { useMediaQuery } from '@/lib/media'
import { resumeVod, withProgress } from '@/lib/vod'
import { openAddonTitle, openSeries } from '@/lib/cinemaIntent'
import { addonItem, addonPlayback, needsAddonStreams } from '@/lib/addonPlayback'
import { CINEMA_SLUG, LIVE_SLUG, OPERATIONS_SLUG, PLAYLISTS_SLUG, parseRoute, routeHash } from '@/lib/routes'
import type { OperationsTab } from '@/lib/routes'
import { ADDON_SETTINGS_HASH, addonUrlFromHash, stashAddonLink, stashTvCode, tvCodeFromHash } from '@/lib/addonLink'
import { useBackToClose } from '@/hooks/useBackToClose'

const OperationsPanel = lazy(() => import('@/components/OperationsPanel'))
const StatsPanel = lazy(() => import('@/components/StatsPanel'))
const SettingsPanel = lazy(() => import('@/components/SettingsPanel'))
const DebugPanel = lazy(() => import('@/components/DebugPanel'))
const ProfilePanel = lazy(() => import('@/components/ProfilePanel'))
const AddonsPanel = lazy(() => import('@/components/AddonsPanel'))
const PlaylistsPanel = lazy(() => import('@/components/PlaylistsPanel'))

interface CategoryData {
  category: Category
  groups: ChannelGroup[]
  countries: { country: string; count: number }[]
  loaded: boolean
}

// Abas do servidor antigo (perfis) e do índice único de canais (categorias):
// o servidor novo manda as segundas, cada uma um filtro pré-aplicado.
const CATEGORY_ORDER = [
  'destaque', 'abertos', 'esportes', 'noticias', 'filmes-series', 'filmes', 'series',
  'infantil', 'documentarios', 'ciencia', 'musica', 'religiosos', 'entretenimento',
  'educacao', 'compras', 'radio', 'oficiais', 'latam', 'portugues', 'internacional',
  'outros', 'todos',
]

const VIRTUAL_FAVORITES: Category = { slug: '__favorites__', title: 'Meus Favoritos', count: 0 }
const VIRTUAL_HISTORY: Category = { slug: '__history__', title: 'Assistido Recentemente', count: 0 }

type BackendRefreshResult = 'ready' | 'retry' | 'incompatible' | 'aborted'

function sortCategories(items: Category[]): Category[] {
  return [...items].sort((a, b) => {
    const ia = CATEGORY_ORDER.indexOf(a.slug)
    const ib = CATEGORY_ORDER.indexOf(b.slug)
    if (ia === -1 && ib === -1) return a.title.localeCompare(b.title, 'pt-BR')
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
  })
}

function sameBackendState(left: BackendStateResponse | null, right: BackendStateResponse): boolean {
  return left !== null && JSON.stringify(left) === JSON.stringify(right)
}

/** Grupo da lista que contém o canal (pela variante ou pela chave). */
function groupIndexOf(groups: ChannelGroup[], channel: Channel): number {
  return groups.findIndex(group => group.key === channel.id || group.variants.some(variant => variant.id === channel.id))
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
  const [categories, setCategories] = useState<Category[]>([])
  const [activeCategory, setActiveCategory] = useState<string>(() => window.location.hash ? parseRoute(window.location.hash).slug : loadLibrary().workspace?.home ?? '__hub__')
  const [operationsTab, setOperationsTab] = useState<OperationsTab>(() => parseRoute(window.location.hash).tab)
  const [kids, setKids] = useState(false)
  const [activeBrand, setActiveBrand] = useState<string | null>(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [fullBrands, setFullBrands] = useState<Record<string, { brand: string; count: number }[]>>({})
  const [categoryData, setCategoryData] = useState<Map<string, CategoryData>>(new Map())
  const [player, setPlayer] = useState<PlayerState>({ channel: null, isOpen: false, mode: 'inline' })
  // Lista da tela que abriu o player: base do zapping (canal anterior/próximo).
  const [gridZapList, setGridZapList] = useState<ChannelGroup[]>([])
  const [lastChannel, setLastChannel] = useState<{ channel: Channel; variants?: ChannelVariant[] } | null>(null)
  const playerRef = useRef(player)
  const [searchOpen, setSearchOpen] = useState(false)
  const [backendReady, setBackendReady] = useState(false)
  // Identidade do catálogo em tela; `useCatalogWatch` compara com o backend.
  const catalogSignatureRef = useRef<string | null>(null)
  const [backendBootstrapComplete, setBackendBootstrapComplete] = useState(false)
  const [backendState, setBackendState] = useState<BackendStateResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [mpvAvailable, setMpvAvailable] = useState(false)
  const requestedCategorySlugs = useRef<Set<string>>(new Set())
  const backendFailures = useRef(0)
  const backendRefreshInFlight = useRef<Promise<BackendRefreshResult> | null>(null)
  const library = useLibrary(backendReady)
  const sidebarPreferences = useSidebarPreferences(categories, library.workspace?.categories,
    library.customize ? value => library.customize?.({ categories: value }) : undefined)
  const { favorites, history, pushHistory, clearHistory } = library
  const favoriteGroups = useFavoriteGroups(
    library.favoriteEntries,
    // Sempre resolvidos: o coração de um card avulso (recentes, busca) só
    // reconhece o favorito conhecendo as fontes do grupo atual.
    backendReady,
    library.refreshFavorites,
  )
  // Menu lateral fechado no celular fica fora da árvore de acessibilidade.
  const drawerNav = useMediaQuery('(max-width: 767px)')

  useEffect(() => { playerRef.current = player }, [player])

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
          // Poll a cada 10 s: só troca o objeto quando algo mudou, senão a
          // árvore inteira (e os cards) redesenhava sem motivo.
          setBackendState(previous => (sameBackendState(previous, state) ? previous : state))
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
          setError(window.electron
            ? 'O backend parou de responder. O Electron tentará reiniciá-lo automaticamente; abra Operações ou Debug para acompanhar.'
            : 'O backend parou de responder. Confira se o servidor está no ar e tente de novo.')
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
              catalogSignatureRef.current = catalogSignature(res)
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
            category: { ...cat, count: res.total },
            groups: res.groups,
            countries: res.countries ?? [],
            loaded: true,
          })
          return next
        })
        // O menu repete o total da lista: entre as duas respostas um jogo pode
        // terminar, e o número mudava ao abrir a categoria.
        setCategories(prev => prev.some(item => item.slug === slug && item.count !== res.total)
          ? prev.map(item => (item.slug === slug ? { ...item, count: res.total } : item))
          : prev)
      } else {
        requestedCategorySlugs.current.delete(slug)
      }
    } catch {
      requestedCategorySlugs.current.delete(slug)
    }
  }, [categories])

  // Só a categoria aberta (ou as fontes de uma categoria personalizada) é
  // carregada. Antes o boot pré-buscava as 12 categorias: ~3,6 MB de JSON
  // mesmo com o usuário parado na tela inicial.
  useEffect(() => {
    if (!backendReady || activeCategory.startsWith('__')) return
    const custom = sidebarPreferences.preferences.custom.find(item => customCategorySlug(item.id) === activeCategory)
    return deferEffect(() => {
      for (const slug of custom?.sourceSlugs ?? [activeCategory]) void loadCategory(slug)
    })
  }, [activeCategory, backendReady, loadCategory, sidebarPreferences.preferences.custom])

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

  // O progresso muda a cada poucos segundos: pela ref, sem recriar os callbacks.
  const { continueWatching } = library
  const progressRef = useRef(continueWatching)
  useEffect(() => { progressRef.current = continueWatching }, [continueWatching])

  // Todo título passa por aqui, então é aqui que ele encontra o próprio progresso.
  const showPlayer = useCallback((opened: Channel, mode: 'inline' | 'mpv', sources?: ChannelVariant[]) => {
    const [channel, variants] = withProgress(opened, sources, progressRef.current)
    const previous = playerRef.current
    // "Último canal" só muda quando troca de canal, não de fonte do mesmo canal.
    if (
      previous.isOpen && previous.channel && previous.channel.id !== channel.id
      && !(variants ?? []).some(variant => variant.id === previous.channel?.id)
    ) {
      setLastChannel({ channel: previous.channel, variants: previous.variants })
    }
    setPlayer(p => ({ channel, isOpen: true, mode, variants, minimized: p.isOpen ? p.minimized : false }))
    pushHistory(channel)
  }, [pushHistory])

  // Cada abertura ou fechamento invalida a busca de fontes que ainda corre.
  const playRequest = useRef(0)
  const openPlayer = useCallback((channel: Channel, mode: 'inline' | 'mpv' = 'inline', variants?: ChannelVariant[]) => {
    playRequest.current += 1
    showPlayer(channel, mode, variants)
  }, [showPlayer])

  // O player também troca de fonte sozinho, quando a atual falha. Isso não é
  // uma escolha nova: o título que a pessoa acabou de pedir continua valendo.
  const playFromPlayer = useCallback((channel: Channel, mode: 'inline' | 'mpv' = 'inline', variants?: ChannelVariant[]) => {
    const current = playerRef.current.channel?.id
    if (current && variants?.some(variant => variant.id === current)) showPlayer(channel, mode, variants)
    else openPlayer(channel, mode, variants)
  }, [openPlayer, showPlayer])

  // Para quem ainda vai consultar o catálogo antes de tocar.
  const beginOpening = useCallback(() => {
    const request = playRequest.current += 1
    return (channel: Channel, variants?: ChannelVariant[], mode: 'inline' | 'mpv' = 'inline') => {
      if (playRequest.current === request) openPlayer(channel, mode, variants)
    }
  }, [openPlayer])

  // Início, favoritos e recentes guardam uma fonte só. Filme salvo busca as
  // fontes atuais antes de tocar, porque a URL guardada pode ter morrido.
  const openSaved = useCallback((channel: Channel, mode: 'inline' | 'mpv' = 'inline', variants?: ChannelVariant[]) => {
    // ADD-11: título de addon começado em outro aparelho vem sem a URL.
    if (!variants?.length && needsAddonStreams(channel)) {
      const open = beginOpening()
      const item = addonItem(channel)
      const request = playRequest.current
      void addonPlayback(channel).then(found => {
        if (found) open(found[0], found[1], mode)
        else if (item && playRequest.current === request) {
          // Nenhum stream tocável agora: a ficha mostra o motivo de cada addon.
          openAddonTitle(item)
          window.location.hash = '#/cinema'
        }
      })
      return
    }
    if (variants?.length || !channel.id.startsWith('vod_')) return openPlayer(channel, mode, variants)
    const play = beginOpening()
    void resumeVod(channel).then(([current, sources]) => play(current, sources, mode))
  }, [beginOpening, openPlayer])

  const closeSearch = useCallback(() => setSearchOpen(false), [])
  const closePlayer = useCallback(() => {
    playRequest.current += 1
    setPlayer(p => ({ ...p, isOpen: false, channel: null, minimized: false }))
  }, [])

  const toggleMinimized = useCallback(() => {
    setPlayer(p => ({ ...p, minimized: !p.minimized }))
  }, [])

  const historyGroups = useMemo(() => history.map(channelToGroup), [history])
  // Lista de zapping derivada: favoritos/recentes vêm direto da biblioteca;
  // nas categorias comuns, a grade informa os grupos visíveis (onGroupsChange).
  const homeZapList = useMemo(() => {
    const seen = new Set<string>()
    return [...favoriteGroups, ...historyGroups].filter(group => {
      const ids = [group.key, ...group.variants.map(variant => variant.id)]
      if (ids.some(id => seen.has(id))) return false
      for (const id of ids) seen.add(id)
      return true
    })
  }, [favoriteGroups, historyGroups])
  const zapList = activeCategory === '__favorites__'
    ? favoriteGroups
    : activeCategory === '__history__'
      ? historyGroups
      : activeCategory === '__hub__'
        ? homeZapList
        : gridZapList

  const zapIndex = player.channel ? groupIndexOf(zapList, player.channel) : -1
  const canZap = zapIndex >= 0 && zapList.length > 1
  const zap = useCallback((direction: 1 | -1) => {
    if (!canZap) return
    const next = zapList[(zapIndex + direction + zapList.length) % zapList.length]
    openSaved(next.primary, 'inline', next.variant_count > 1 ? next.variants : undefined)
  }, [canZap, openSaved, zapIndex, zapList])

  const goToLastChannel = useCallback(() => {
    if (lastChannel) openPlayer(lastChannel.channel, 'inline', lastChannel.variants)
  }, [lastChannel, openPlayer])

  const switchPlayerMode = useCallback((mode: 'inline' | 'mpv') => {
    setPlayer(p => p.mode === mode ? p : { ...p, mode })
  }, [])

  useBackToClose(player.isOpen && !player.minimized, closePlayer)
  useBackToClose(searchOpen, closeSearch)

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      // Allow browser default when typing.
      const t = e.target
      if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement) return
      // If a modal or control already handled it, don't double-handle.
      if (e.defaultPrevented) return

      // Mini-player não captura o teclado: a navegação continua normal.
      const playerFocused = player.isOpen && !player.minimized
      if (e.key === 'Escape') {
        if (searchOpen) { setSearchOpen(false); return }
        if (playerFocused) { closePlayer(); return }
      }
      if (e.key === '/' && !playerFocused && !searchOpen) {
        e.preventDefault()
        setSearchOpen(true)
      }
      if ((e.key === 'k' || e.key === 'K') && (e.ctrlKey || e.metaKey) && !playerFocused && !searchOpen) {
        e.preventDefault()
        setSearchOpen(true)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [player.isOpen, player.minimized, searchOpen, closePlayer])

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


  // Favorito guarda a chave do grupo; o card de "assistidos recentemente" e o
  // resultado avulso só conhecem o id de uma fonte. Sem esta ponte o coração
  // voltava a aparecer vazio assim que o backend resolvia o favorito, e um
  // segundo toque criava outro.
  const favoriteBySource = useMemo(() => {
    const map = new Map<string, ChannelGroup>()
    for (const group of favoriteGroups) {
      for (const variant of group.variants) map.set(variant.id, group)
    }
    return map
  }, [favoriteGroups])
  const { isFavorite: libraryIsFavorite, toggleFavorite: libraryToggleFavorite } = library
  const favoriteOf = useCallback((group: ChannelGroup): ChannelGroup | undefined => {
    if (libraryIsFavorite(group)) return undefined
    return favoriteBySource.get(group.key) ?? group.variants.map(variant => favoriteBySource.get(variant.id)).find(Boolean)
  }, [favoriteBySource, libraryIsFavorite])
  const isFavorite = useCallback(
    (group: ChannelGroup) => libraryIsFavorite(group) || favoriteOf(group) !== undefined,
    [favoriteOf, libraryIsFavorite],
  )
  const toggleFavorite = useCallback(
    (group: ChannelGroup) => libraryToggleFavorite(favoriteOf(group) ?? group),
    [favoriteOf, libraryToggleFavorite],
  )

  const contextValue = useMemo<AppContextValue>(() => ({
    ...library,
    isFavorite,
    toggleFavorite,
    nowPlaying: player.channel,
    mpvAvailable,
  }), [isFavorite, library, mpvAvailable, player.channel, toggleFavorite])

  const activeData = categoryData.get(activeCategory) ?? customCategoryData.get(activeCategory)
  const missingCategory = !activeData && !sidebarPreferences.allCategories.some(item => item.slug === activeCategory)
  const showFocusedSkeleton = backendReady
    && !activeCategory.startsWith('__')
    && activeCategory !== 'destaque'
    && !missingCategory && !activeData?.loaded
  const showFocusedEmpty = backendReady
    && !activeCategory.startsWith('__')
    && activeCategory !== 'destaque'
    && (missingCategory || (activeData?.loaded && activeData.groups.length === 0))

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

  const syncedHash = useRef(window.location.hash)
  const navigate = useCallback((slug: string, tab: OperationsTab = 'overview') => {
    setKids(false)
    const route = routeHash(slug, tab)
    const parsed = parseRoute(route)
    setActiveCategory(parsed.slug)
    setOperationsTab(parsed.tab)
    setActiveBrand(null)
    setSidebarOpen(false)
    if (window.location.hash !== route) window.history.pushState(null, '', route)
    syncedHash.current = window.location.hash
  }, [])

  const selectCategory = useCallback((slug: string) => {
    if (slug === '__search__') { setSidebarOpen(false); setSearchOpen(true); return }
    navigate(slug)
  }, [navigate])
  useEffect(() => {
    document.querySelector('main')?.scrollTo?.({ top: 0, behavior: 'instant' })
  }, [activeCategory])
  const selectOperationsTab = useCallback((tab: OperationsTab) => navigate(OPERATIONS_SLUG, tab), [navigate])

  useEffect(() => {
    const syncRoute = () => {
      // Link de instalação de addon: guarda a URL e abre Configurações; o
      // usuário confere e instala lá.
      const addonLink = addonUrlFromHash(window.location.hash)
      if (addonLink) {
        stashAddonLink(addonLink)
        window.location.replace(ADDON_SETTINGS_HASH)
        return
      }
      const tvCode = tvCodeFromHash(window.location.hash)
      if (tvCode) {
        stashTvCode(tvCode)
        window.location.replace(ADDON_SETTINGS_HASH)
        return
      }
      // Voltar que só fecha o player ou a busca não muda a página de baixo.
      if (window.location.hash === syncedHash.current) return
      syncedHash.current = window.location.hash
      setKids(false)
      const route = parseRoute(window.location.hash)
      setActiveCategory(route.slug)
      setOperationsTab(route.tab)
      setActiveBrand(null)
      setSidebarOpen(false)
    }
    window.addEventListener('hashchange', syncRoute)
    window.addEventListener('popstate', syncRoute)
    if (addonUrlFromHash(window.location.hash) || tvCodeFromHash(window.location.hash)) syncRoute()
    return () => {
      window.removeEventListener('hashchange', syncRoute)
      window.removeEventListener('popstate', syncRoute)
    }
  }, [])

  useEffect(() => {
    const bridge = window.electron
    if (!bridge?.takeAddonLink) return undefined
    const pull = () => {
      void bridge.takeAddonLink?.().then(url => {
        if (!url) return
        stashAddonLink(url)
        window.location.hash = ADDON_SETTINGS_HASH
      }).catch(() => undefined)
    }
    pull()
    return bridge.onAddonLink?.(pull)
  }, [])

  const selectBrand = useCallback((slug: string, brand: string) => {
    setActiveCategory(slug)
    setActiveBrand(prev => (prev === brand ? null : brand))
    setSidebarOpen(false)
  }, [])

  const applyCatalog = useCallback((res: CategoriesResponse) => {
    catalogSignatureRef.current = catalogSignature(res)
    requestedCategorySlugs.current.clear()
    setCategoryData(new Map())
    setFullBrands({})
    setCategories(sortCategories(res.categories))
    void refreshBackendState()
  }, [refreshBackendState])

  const refreshSeq = useRef(0)
  const refreshCatalog = useCallback(() => {
    const seq = ++refreshSeq.current
    void fetchCategories().then(res => {
      if (res.ok && seq === refreshSeq.current) applyCatalog(res)
    }).catch(() => {})
  }, [applyCatalog])

  const readCatalogSignature = useCallback(() => catalogSignatureRef.current, [])
  useCatalogWatch(backendReady, readCatalogSignature, applyCatalog)

  const allSidebarCategories = [
    ...(favorites.length > 0 ? [{ ...VIRTUAL_FAVORITES, count: favorites.length }] : []),
    ...(history.length > 0 ? [{ ...VIRTUAL_HISTORY, count: history.length }] : []),
    ...sidebarPreferences.visibleCategories,
  ]

  return (
    <AppContext.Provider value={contextValue}>
      <div className="px-safe relative flex h-full min-h-[var(--shell-height)] flex-col overflow-hidden bg-[#07070D] text-ink-100">
        <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(180deg,rgba(124,58,237,0.10),transparent_22%),linear-gradient(90deg,rgba(255,255,255,0.025)_1px,transparent_1px),linear-gradient(180deg,rgba(255,255,255,0.018)_1px,transparent_1px)] bg-[length:auto,44px_44px,44px_44px]" />
        <TitleBar
          nowPlaying={player.channel}
          onSearch={() => setSearchOpen(true)}
        />

        <div className="relative flex min-h-0 flex-1 overflow-hidden">
          {/* Overlay para fechar o drawer em janelas estreitas */}
          {sidebarOpen && (
            <button
              onClick={() => setSidebarOpen(false)}
              aria-label="Fechar menu lateral"
              className="absolute inset-0 z-30 bg-black/60 backdrop-blur-sm md:hidden"
            />
          )}
          <div
            inert={drawerNav && !sidebarOpen}
            className={`absolute inset-y-0 left-0 z-40 max-md:w-full transition-transform duration-200 md:static md:z-auto md:translate-x-0 ${
              sidebarOpen ? 'translate-x-0' : '-translate-x-full'
            }`}
          >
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
              onClearHistory={clearHistory}
              nowPlaying={player.channel}
            />
          </div>

          <main inert={drawerNav && sidebarOpen} className="min-w-0 flex-1 overflow-y-auto overflow-x-hidden scroll-smooth [scrollbar-gutter:stable] bg-black/[0.10] data-[mini]:max-sm:pb-20" data-mini={player.isOpen && player.minimized ? '' : undefined} aria-label="Biblioteca IPTV" data-route={activeCategory === CINEMA_SLUG ? 'cinema' : 'live'} aria-busy={!backendReady || showFocusedSkeleton}>
            <Suspense fallback={<p role="status" className="p-4 text-ink-400">Carregando…</p>}>
            {activeCategory === '__hub__' ? (
              <HubPanel categories={sidebarPreferences.visibleCategories}
                onNavigate={selectCategory}
                onPlay={openSaved}
                onClearHistory={clearHistory}
                favorites={favoriteGroups}
                history={history}
              />
            ) : activeCategory === '__admin__' ? (
              <Administration navigate={selectCategory} />
            ) : activeCategory === '__addons__' ? (
              <section className="mx-auto max-w-4xl p-[var(--page-pad)]"><h1 className="my-4 text-xl font-bold">Addons</h1><AddonsPanel backendReady={backendReady}/></section>
            ) : activeCategory === '__list__' ? (
              <SavedPage navigate={selectCategory} begin={beginOpening}/>
            ) : activeCategory === '__resume__' ? (
              library.continueWatching.length ? <ResumeRow all entries={library.continueWatching} onPlay={(channel, variants) => openSaved(channel, 'inline', variants)}/> : <p className="p-6">Nenhum título em andamento.</p>
            ) : activeCategory === LIVE_SLUG || activeCategory === '__guide__' ? (
              <LivePanel guide={activeCategory === '__guide__'}
                backendReady={backendReady}
                categories={sidebarPreferences.visibleCategories}
                onNavigate={selectCategory}
                onPlay={openPlayer}
                onGroupsChange={setGridZapList}
              />
            ) : activeCategory === CINEMA_SLUG ? (
              <CinemaPanel
                kids={kids}
                onPlay={(channel, variants) => openPlayer(channel, 'inline', variants)}
                onResume={channel => openSaved(channel)}
              />
            ) : activeCategory === PLAYLISTS_SLUG ? (
              <PlaylistsPanel backendReady={backendReady} onChange={refreshCatalog} />
            ) : activeCategory === OPERATIONS_SLUG && !window.electron
              && (operationsTab === 'overview' || operationsTab === 'stats') ? (
              // No navegador e no PWA o pipeline não roda: o menu leva só às
              // estatísticas, como no app Android. As outras abas seguem
              // abrindo pelo link direto (`#/operations/history`).
              <StatsPanel backendReady={backendReady} />
            ) : activeCategory === OPERATIONS_SLUG ? (
              <OperationsPanel
                tab={operationsTab}
                onTabChange={selectOperationsTab}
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
                onOperations={window.electron ? () => selectCategory('__operations__') : undefined}
              />
            ) : !backendReady ? (
              <LoadingState />
            ) : (
              <>
                <div className="space-y-7 px-[var(--page-pad)] py-5 sm:py-6 desktop:space-y-9 desktop:py-7">
                  {/* Favoritos (virtual row) */}
                  {favorites.length > 0 && activeCategory === '__favorites__' && (
                    <CategoryRow
                      category={{ ...VIRTUAL_FAVORITES, count: favoriteGroups.length }}
                      groups={favoriteGroups}
                      onPlay={openSaved}
                      isActive={activeCategory === '__favorites__'}
                    />
                  )}
                  {favorites.length === 0 && activeCategory === '__favorites__' && (
                    <EmptyState
                      icon={<Heart size={40} aria-hidden="true" />}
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
                      groups={historyGroups}
                      onPlay={openSaved}
                      isActive={activeCategory === '__history__'}
                    />
                  )}
                  {history.length === 0 && activeCategory === '__history__' && (
                    <EmptyState
                      icon={<History size={40} aria-hidden="true" />}
                      title="Nada assistido ainda"
                      message="Os canais que você abrir aparecem aqui para você retomar de onde parou."
                      actionLabel="Explorar canais"
                      onAction={() => selectCategory('destaque')}
                    />
                  )}

                  {activeCategory === 'esportes' && <LivePanel sportsOnly backendReady={backendReady} categories={[]} onNavigate={selectCategory} onPlay={openPlayer} />}
                  {activeCategory === 'infantil' && <button className="btn-violet m-3 min-h-11" onClick={() => { navigate('__cinema__'); setKids(true) }}>Abrir desenhos no Cinema</button>}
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
                      onGroupsChange={setGridZapList}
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
            </Suspense>
          </main>
        </div>

        {player.isOpen && player.channel && (
          <VideoPlayer
            channel={player.channel}
            mode={player.mode}
            variants={player.variants}
            onClose={closePlayer}
            onSwitchMode={switchPlayerMode}
            onPlay={playFromPlayer}
            minimized={Boolean(player.minimized)}
            onToggleMinimize={toggleMinimized}
            onZap={canZap ? zap : undefined}
            onLastChannel={lastChannel ? goToLastChannel : undefined}
            neighbours={canZap ? zapList : undefined}
          />
        )}

        <MobileTabBar
          activeCategory={activeCategory}
          onNavigate={selectCategory}
          onSearch={() => { setSearchOpen(true); setSidebarOpen(false) }}
          onMenu={() => setSidebarOpen(open => !open)}
          menuOpen={sidebarOpen}
        />

        {searchOpen && (
          <SearchOverlay
            onClose={closeSearch}
            onPlay={openPlayer}
            onOpenSeries={series => {
              openSeries(series)
              selectCategory(CINEMA_SLUG)
            }}
            onOpenAddonTitle={item => {
              openAddonTitle(item)
              selectCategory(CINEMA_SLUG)
            }}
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
  onOperations?: () => void
}) {
  return (
    <div className="flex min-h-full flex-col items-center justify-center bg-bg-base px-6 py-12 text-ink-400">
      <AlertTriangle size={48} className="mb-4 text-amber-300/60" aria-hidden="true" />
      <div className="mb-2 text-lg font-semibold text-ink-200">Backend indisponível</div>
      <div className="max-w-md text-center text-sm leading-relaxed">{message}</div>
      <div className="mt-4 rounded-xl border border-violet-500/15 bg-bg-elevated px-4 py-3 text-xs text-ink-500">
        Diagnóstico manual: <span className="font-mono text-violet-300">python3 src/control_room_server.py --host 127.0.0.1 --port 8472</span>
      </div>
      <div className="mt-6 flex flex-wrap justify-center gap-2">
        {onOperations && <button onClick={onOperations} className="btn-ghost">Abrir Operações</button>}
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
      <CircleDashed size={40} className="mx-auto mb-3 text-ink-500" aria-hidden="true" />
      <h2 className="mb-2 text-base font-bold text-ink-200">{title}</h2>
      <p className="mx-auto max-w-lg text-sm leading-relaxed text-ink-500">{message}</p>
      <button onClick={onSearch} className="btn-ghost mt-6 text-sm">
        Buscar canais
      </button>
    </div>
  )
}
