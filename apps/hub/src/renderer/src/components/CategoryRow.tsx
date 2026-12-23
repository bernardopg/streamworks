import { useRef, useState, useCallback, useEffect } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import type { Category, Channel, ChannelGroup, ChannelVariant } from '@/types'
import { fetchChannelGroups } from '@/api/client'
import ChannelCard from './ChannelCard'
import { useArrowNav } from '@/hooks/useArrowNav'
import { serverCardCount } from '@/lib/groups'

interface Props {
  category: Category
  groups: ChannelGroup[]
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  isActive: boolean
}

export default function CategoryRow({ category, groups: initialGroups, onPlay, isActive }: Props) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const onArrowNav = useArrowNav('row')
  const dragRef = useRef<{ dragging: boolean; startX: number; scrollLeft: number }>({
    dragging: false, startX: 0, scrollLeft: 0,
  })
  const [groups, setGroups] = useState(initialGroups)
  const [loadingMore, setLoadingMore] = useState(false)
  const [hasMore, setHasMore] = useState(
    !category.slug.startsWith('__') && category.count > serverCardCount(initialGroups)
  )

  // Props novas reiniciam a fileira durante o render (estado derivado); só o
  // scroll do DOM fica no efeito.
  const [previous, setPrevious] = useState({ slug: category.slug, count: category.count, initialGroups })
  if (
    previous.slug !== category.slug
    || previous.count !== category.count
    || previous.initialGroups !== initialGroups
  ) {
    setPrevious({ slug: category.slug, count: category.count, initialGroups })
    setGroups(initialGroups)
    setHasMore(!category.slug.startsWith('__') && category.count > serverCardCount(initialGroups))
  }

  useEffect(() => {
    scrollRef.current?.scrollTo({ left: 0 })
  }, [category.slug, category.count, initialGroups])

  const scroll = (dir: 'left' | 'right') => {
    const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    scrollRef.current?.scrollBy({ left: dir === 'right' ? 720 : -720, behavior: prefersReduced ? 'auto' : 'smooth' })
  }

  const loadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return
    setLoadingMore(true)
    try {
      const currentLength = serverCardCount(groups)
      const res = await fetchChannelGroups({
        category: category.slug,
        limit: 40,
        offset: currentLength,
      })
      if (res.ok && res.groups.length > 0) {
        setGroups(prev => [...prev, ...res.groups])
        setHasMore(currentLength + serverCardCount(res.groups) < res.total)
      } else {
        setHasMore(false)
      }
    } catch {
      setHasMore(false)
    } finally {
      setLoadingMore(false)
    }
  }, [category.slug, groups, hasMore, loadingMore])

  // Load more when scroll reaches end
  const handleScroll = useCallback(() => {
    const el = scrollRef.current
    if (!el || !hasMore || loadingMore) return
    if (el.scrollLeft + el.clientWidth >= el.scrollWidth - 240) {
      void loadMore()
    }
  }, [hasMore, loadingMore, loadMore])

  const isVirtual = category.slug.startsWith('__')

  return (
    <section className="animate-fade-in" aria-labelledby={`row-${category.slug}`}>
      {/* Row header */}
      <div className="mb-3 flex items-center justify-between">
        <div className="flex min-w-0 items-center gap-2">
          {isActive && !isVirtual && (
            <div className="h-5 w-1 flex-shrink-0 rounded-full bg-gradient-to-b from-violet-400 to-violet-700" />
          )}
          {isVirtual && (
            <div className="h-5 w-1 flex-shrink-0 rounded-full bg-gradient-to-b from-emerald-400 to-emerald-700" />
          )}
          <h2 id={`row-${category.slug}`} className={`truncate text-sm font-bold transition-colors ${
            isActive && !isVirtual ? 'text-violet-300'
            : isVirtual ? 'text-emerald-300'
            : 'text-ink-300'
          }`}>
            {category.title}
          </h2>
          <span className="font-mono text-xs text-ink-500">
            {groups.length}{hasMore ? '+' : ''}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          {hasMore && !loadingMore && (
            <button
              onClick={() => void loadMore()}
              className="mr-1 min-h-10 rounded-md px-3 py-2 text-[11px] font-medium text-violet-400 transition-colors hover:bg-violet-500/10 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
            >
              Ver mais
            </button>
          )}
          {loadingMore && (
            <div className="mr-1.5 h-3.5 w-3.5 rounded-full border-2 border-violet-500 border-t-transparent animate-spin" />
          )}
          <button
            onClick={() => scroll('left')}
            className="touch-hide hidden h-11 w-11 items-center justify-center rounded-md border border-ink-800 bg-bg-elevated text-base text-ink-500 transition-all hover:border-violet-700/50 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/30 sm:flex"
            aria-label={`Rolar ${category.title} para a esquerda`}
          >
            <ChevronLeft size={18} aria-hidden="true" />
          </button>
          <button
            onClick={() => scroll('right')}
            className="touch-hide hidden h-11 w-11 items-center justify-center rounded-md border border-ink-800 bg-bg-elevated text-base text-ink-500 transition-all hover:border-violet-700/50 hover:text-violet-300 focus:outline-none focus:ring-2 focus:ring-violet-500/30 sm:flex"
            aria-label={`Rolar ${category.title} para a direita`}
          >
            <ChevronRight size={18} aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Scrollable row */}
      <div
        ref={scrollRef}
        className="channels-scroll"
        onScroll={handleScroll}
        onKeyDown={onArrowNav}
        aria-label={category.title}
        onMouseDown={(e) => {
          const el = scrollRef.current
          if (!el) return
          dragRef.current = { dragging: true, startX: e.pageX - el.offsetLeft, scrollLeft: el.scrollLeft }
          el.style.cursor = 'grabbing'
          el.style.userSelect = 'none'
        }}
        onMouseMove={(e) => {
          const d = dragRef.current
          if (!d.dragging) return
          const el = scrollRef.current
          if (!el) return
          const x = e.pageX - el.offsetLeft
          el.scrollLeft = d.scrollLeft - (x - d.startX)
        }}
        onMouseUp={() => {
          dragRef.current.dragging = false
          if (scrollRef.current) { scrollRef.current.style.cursor = ''; scrollRef.current.style.userSelect = '' }
        }}
        onMouseLeave={() => {
          dragRef.current.dragging = false
          if (scrollRef.current) { scrollRef.current.style.cursor = ''; scrollRef.current.style.userSelect = '' }
        }}
      >
        {groups.map(group => (
          <ChannelCard key={group.key} group={group} onPlay={onPlay} />
        ))}

        {/* Loading skeleton cards */}
        {loadingMore && (
          <>
            {[1, 2, 3].map(i => (
              <div key={i} className="skeleton h-44 w-44 flex-shrink-0 rounded-xl" />
            ))}
          </>
        )}

        <div className="w-1 flex-shrink-0" />
      </div>
    </section>
  )
}
