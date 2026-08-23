import { useRef, useState, useCallback, useEffect } from 'react'
import type { Category, Channel, ChannelGroup, ChannelVariant } from '@/types'
import { fetchChannelGroups } from '@/api/client'
import ChannelCard from './ChannelCard'
import EmptyState from './EmptyState'
import { useArrowNav } from '@/hooks/useArrowNav'

const GRID_STYLE: React.CSSProperties = {
  gridTemplateColumns: 'repeat(auto-fill, minmax(var(--card-min), 1fr))',
}

function uniqueGroups(groups: ChannelGroup[]): ChannelGroup[] {
  const seen = new Set<string>()
  return groups.filter(group => {
    if (seen.has(group.key)) return false
    seen.add(group.key)
    return true
  })
}

interface Props {
  category: Category
  groups: ChannelGroup[]
  brandFilter: string | null
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  onClearBrand: () => void
}

export default function CategoryGrid({ category, groups: initialGroups, brandFilter, onPlay, onClearBrand }: Props) {
  const sentinelRef = useRef<HTMLDivElement>(null)
  const loadingMoreRef = useRef(false)
  const onArrowNav = useArrowNav('grid')
  const [groups, setGroups] = useState(() => uniqueGroups(initialGroups))
  const [loadingMore, setLoadingMore] = useState(false)
  const [hasMore, setHasMore] = useState(category.count > initialGroups.length)

  // Sem marca, a prateleira já vem paginada do App.
  useEffect(() => {
    if (brandFilter) return
    const uniqueInitialGroups = uniqueGroups(initialGroups)
    setGroups(uniqueInitialGroups)
    setHasMore(category.count > uniqueInitialGroups.length)
  }, [category.slug, category.count, initialGroups, brandFilter])

  // Com marca, o recorte tem de ser refeito no servidor: filtrar as páginas já
  // baixadas mostrava um SporTV de cinco e nunca chegava aos outros (a
  // prateleira tem centenas de grupos). `initialGroups` fica FORA das
  // dependências de propósito: uma atualização de fundo da prateleira não pode
  // reiniciar a lista filtrada e jogar o usuário de volta ao topo.
  useEffect(() => {
    if (!brandFilter) return
    let cancelled = false
    setGroups([])
    setHasMore(false)
    setLoadingMore(true)
    fetchChannelGroups({ category: category.slug, brand: brandFilter, limit: 60 })
      .then(res => {
        if (cancelled) return
        if (!res.ok) return
        const unique = uniqueGroups(res.groups)
        setGroups(unique)
        setHasMore(unique.length < res.total)
      })
      .catch(() => { if (!cancelled) setHasMore(false) })
      .finally(() => { if (!cancelled) setLoadingMore(false) })
    return () => { cancelled = true }
  }, [category.slug, brandFilter])

  const loadMore = useCallback(async () => {
    // IntersectionObserver e o efeito do filtro podem disparar no mesmo frame.
    // O ref funciona como mutex imediato; state sozinho só muda no próximo render.
    if (loadingMoreRef.current || !hasMore) return
    loadingMoreRef.current = true
    setLoadingMore(true)
    try {
      const currentLength = groups.length
      const res = await fetchChannelGroups({
        category: category.slug,
        brand: brandFilter ?? undefined,
        limit: 60,
        offset: currentLength,
      })
      if (res.ok && res.groups.length > 0) {
        setGroups(prev => uniqueGroups([...prev, ...res.groups]))
        setHasMore(currentLength + res.groups.length < res.total)
      } else {
        setHasMore(false)
      }
    } catch {
      setHasMore(false)
    } finally {
      loadingMoreRef.current = false
      setLoadingMore(false)
    }
  }, [brandFilter, category.slug, groups.length, hasMore])

  // Auto-carrega ao chegar perto do fim (IntersectionObserver no sentinela).
  useEffect(() => {
    const el = sentinelRef.current
    if (!el || !hasMore) return
    const io = new IntersectionObserver(
      entries => { if (entries[0]?.isIntersecting) void loadMore() },
      { rootMargin: '600px' },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [hasMore, loadMore])

  // O recorte por marca já chega pronto do servidor.
  const visible = groups

  return (
    <section className="mx-auto w-full max-w-[1600px] animate-fade-in" aria-label={category.title}>
      <div className="mb-4 flex items-center gap-3">
        <div className="h-5 w-1 flex-shrink-0 rounded-full bg-gradient-to-b from-violet-400 to-violet-700" />
        <h2 className="text-base font-black tracking-tight text-white">{category.title}</h2>
        {brandFilter ? (
          <button
            onClick={onClearBrand}
            className="flex items-center gap-1.5 rounded-full border border-violet-400/30 bg-violet-500/15 px-3 py-1 text-xs font-bold text-violet-100 transition hover:bg-violet-500/25 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
          >
            {brandFilter}
            <span className="text-violet-300">✕</span>
          </button>
        ) : (
          <span className="font-mono text-xs text-ink-700">{visible.length}{hasMore ? '+' : ''}</span>
        )}
      </div>

      <div
        className="grid gap-[var(--card-gap)]"
        style={GRID_STYLE}
        aria-busy={loadingMore}
        onKeyDown={onArrowNav}
      >
        {visible.map(group => (
          <ChannelCard key={group.key} group={group} onPlay={onPlay} layout="grid" />
        ))}

        {loadingMore && [1, 2, 3, 4, 5, 6].map(i => (
          <div key={i} className="skeleton h-[224px] w-full rounded-xl" aria-hidden="true" />
        ))}
      </div>

      {brandFilter && visible.length === 0 && !loadingMore && (
        <EmptyState
          icon="⊘"
          title={`Sem canais da marca ${brandFilter}`}
          message="Nenhum canal dessa emissora carregado nesta seção. Limpe o filtro para ver todos."
          actionLabel="Limpar filtro"
          onAction={onClearBrand}
        />
      )}

      {/* Sentinela p/ scroll infinito */}
      <div ref={sentinelRef} className="h-1 w-full" />

      {hasMore && !loadingMore && (
        <div className="mt-6 flex justify-center">
          <button
            onClick={() => void loadMore()}
            aria-label={`Carregar mais canais de ${category.title}`}
            className="rounded-xl border border-violet-400/25 bg-violet-500/10 px-5 py-2.5 text-sm font-bold text-violet-200 transition hover:bg-violet-500/20 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
          >
            Carregar mais canais
          </button>
        </div>
      )}
    </section>
  )
}
