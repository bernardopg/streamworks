import { useState, useEffect, useCallback } from 'react'
import { fetchCategories, fetchChannels } from '@/api/client'
import type { Category, Channel, PlayerState } from '@/types'
import { AppContext } from '@/context/AppContext'
import { useFavorites } from '@/hooks/useFavorites'
import { useHistory } from '@/hooks/useHistory'
import Sidebar from '@/components/Sidebar'
import Hero from '@/components/Hero'
import CategoryRow from '@/components/CategoryRow'
import VideoPlayer from '@/components/VideoPlayer'
import SearchOverlay from '@/components/SearchOverlay'
import TitleBar from '@/components/TitleBar'

interface CategoryData {
  category: Category
  channels: Channel[]
  loaded: boolean
}

const CATEGORY_ORDER = [
  'destaque', 'esportes', 'noticias', 'filmes-series',
  'infantil', 'musica', 'religiosos', 'oficiais',
  'latam', 'portugues', 'internacional', 'todos',
]

const VIRTUAL_FAVORITES: Category = { slug: '__favorites__', title: 'Meus Favoritos', count: 0 }
const VIRTUAL_HISTORY: Category = { slug: '__history__', title: 'Assistido Recentemente', count: 0 }

export default function App() {
  const { favorites, isFavorite, toggle: toggleFavorite } = useFavorites()
  const { history, push: pushHistory } = useHistory()

  const [categories, setCategories] = useState<Category[]>([])
  const [activeCategory, setActiveCategory] = useState<string>('destaque')
  const [categoryData, setCategoryData] = useState<Map<string, CategoryData>>(new Map())
  const [player, setPlayer] = useState<PlayerState>({ channel: null, isOpen: false, mode: 'inline' })
  const [searchOpen, setSearchOpen] = useState(false)
  const [backendReady, setBackendReady] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [mpvAvailable, setMpvAvailable] = useState(false)

  useEffect(() => {
    window.electron?.mpvCheck()
      .then((r) => setMpvAvailable(r.available))
      .catch(() => setMpvAvailable(false))
  }, [])

  useEffect(() => {
    const init = async () => {
      for (let i = 0; i < 25; i++) {
        try {
          const res = await fetchCategories()
          if (res.ok) {
            const sorted = [...res.categories].sort((a, b) => {
              const ia = CATEGORY_ORDER.indexOf(a.slug)
              const ib = CATEGORY_ORDER.indexOf(b.slug)
              if (ia === -1 && ib === -1) return 0
              return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
            })
            setCategories(sorted)
            setBackendReady(true)
            return
          }
        } catch { /* server starting */ }
        await new Promise(r => setTimeout(r, 600))
      }
      setError('Servidor IPTV indisponível. Verifique se o backend está rodando na porta 8472.')
    }
    init()
  }, [])

  const loadCategory = useCallback(async (slug: string) => {
    if (categoryData.get(slug)?.loaded) return
    try {
      const res = await fetchChannels({ category: slug, limit: 40 })
      if (res.ok) {
        setCategoryData(prev => {
          const next = new Map(prev)
          const cat = categories.find(c => c.slug === slug)
          if (cat) next.set(slug, { category: cat, channels: res.channels, loaded: true })
          return next
        })
      }
    } catch { /* ignore */ }
  }, [categoryData, categories])

  useEffect(() => {
    if (!backendReady || categories.length === 0) return
    categories.forEach((cat, i) => {
      setTimeout(() => loadCategory(cat.slug), i * 100)
    })
  }, [backendReady, categories]) // eslint-disable-line

  const openPlayer = useCallback((channel: Channel, mode: 'inline' | 'mpv' = 'inline') => {
    setPlayer({ channel, isOpen: true, mode })
    pushHistory(channel)
  }, [pushHistory])

  const closePlayer = useCallback(() => {
    setPlayer(p => ({ ...p, isOpen: false, channel: null }))
  }, [])

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (player.isOpen) { closePlayer(); return }
        if (searchOpen) { setSearchOpen(false); return }
      }
      if (e.key === '/' && !player.isOpen && !searchOpen) {
        e.preventDefault()
        setSearchOpen(true)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [player.isOpen, searchOpen, closePlayer])

  const featuredChannels = categoryData.get('destaque')?.channels ?? []
  const heroChannel = featuredChannels[0] ?? null

  if (error) {
    return (
      <div className="flex flex-col h-full items-center justify-center bg-bg-base text-ink-400">
        <div className="text-5xl mb-4 opacity-40">⚠</div>
        <div className="text-lg font-semibold text-ink-200 mb-2">Backend indisponível</div>
        <div className="text-sm text-center max-w-xs">{error}</div>
        <button onClick={() => window.location.reload()} className="mt-6 btn-ghost">
          Tentar novamente
        </button>
      </div>
    )
  }

  const allSidebarCategories = [
    ...(favorites.length > 0 ? [VIRTUAL_FAVORITES] : []),
    ...(history.length > 0 ? [VIRTUAL_HISTORY] : []),
    ...categories,
  ]

  return (
    <AppContext.Provider value={{
      favorites,
      isFavorite,
      toggleFavorite,
      history,
      pushHistory,
      nowPlaying: player.channel,
      mpvAvailable,
    }}>
      <div className="flex flex-col h-full bg-bg-base overflow-hidden">
        <TitleBar nowPlaying={player.channel} />

        <div className="flex flex-1 overflow-hidden">
          <Sidebar
            categories={allSidebarCategories}
            activeCategory={activeCategory}
            onSelectCategory={setActiveCategory}
            onSearch={() => setSearchOpen(true)}
            nowPlaying={player.channel}
          />

          <main className="flex-1 overflow-y-auto overflow-x-hidden scroll-smooth">
            {!backendReady ? (
              <LoadingState />
            ) : (
              <>
                {heroChannel && activeCategory !== '__favorites__' && activeCategory !== '__history__' && (
                  <Hero channel={heroChannel} onPlay={openPlayer} />
                )}

                <div className="px-6 py-6 space-y-8">
                  {/* Favoritos (virtual row) */}
                  {favorites.length > 0 && (activeCategory === '__favorites__' || activeCategory === 'destaque') && (
                    <CategoryRow
                      category={{ ...VIRTUAL_FAVORITES, count: favorites.length }}
                      channels={favorites}
                      onPlay={openPlayer}
                      isActive={activeCategory === '__favorites__'}
                    />
                  )}

                  {/* Histórico (virtual row) */}
                  {history.length > 0 && (activeCategory === '__history__' || activeCategory === 'destaque') && (
                    <CategoryRow
                      category={{ ...VIRTUAL_HISTORY, count: history.length }}
                      channels={history}
                      onPlay={openPlayer}
                      isActive={activeCategory === '__history__'}
                    />
                  )}

                  {/* Category rows */}
                  {categories.map(cat => {
                    if (activeCategory !== 'destaque' && activeCategory !== cat.slug) return null
                    const data = categoryData.get(cat.slug)
                    if (!data?.loaded || data.channels.length === 0) return null
                    return (
                      <CategoryRow
                        key={cat.slug}
                        category={cat}
                        channels={data.channels}
                        onPlay={openPlayer}
                        isActive={activeCategory === cat.slug}
                      />
                    )
                  })}
                </div>
              </>
            )}
          </main>
        </div>

        {player.isOpen && player.channel && (
          <VideoPlayer
            channel={player.channel}
            mode={player.mode}
            onClose={closePlayer}
            onSwitchMode={(mode) => setPlayer(p => ({ ...p, mode }))}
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
      <div className="skeleton h-80 w-full" />
      <div className="px-6 py-6 space-y-8">
        {[1, 2, 3].map(i => (
          <div key={i}>
            <div className="skeleton h-4 w-36 rounded mb-4" />
            <div className="flex gap-4">
              {[1, 2, 3, 4, 5, 6].map(j => (
                <div key={j} className="skeleton h-36 w-44 rounded-xl flex-shrink-0" />
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
