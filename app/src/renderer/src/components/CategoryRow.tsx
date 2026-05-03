import { useRef, useState, useCallback } from 'react'
import type { Category, Channel } from '@/types'
import { fetchChannels } from '@/api/client'
import ChannelCard from './ChannelCard'

interface Props {
  category: Category
  channels: Channel[]
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void
  isActive: boolean
}

export default function CategoryRow({ category, channels: initialChannels, onPlay, isActive }: Props) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const [channels, setChannels] = useState(initialChannels)
  const [loadingMore, setLoadingMore] = useState(false)
  const [hasMore, setHasMore] = useState(
    !category.slug.startsWith('__') && category.count > initialChannels.length
  )

  const scroll = (dir: 'left' | 'right') => {
    scrollRef.current?.scrollBy({ left: dir === 'right' ? 720 : -720, behavior: 'smooth' })
  }

  const loadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return
    setLoadingMore(true)
    try {
      const res = await fetchChannels({
        category: category.slug,
        limit: 40,
        offset: channels.length,
      })
      if (res.ok && res.channels.length > 0) {
        setChannels(prev => [...prev, ...res.channels])
        setHasMore(channels.length + res.channels.length < res.total)
      } else {
        setHasMore(false)
      }
    } catch {
      setHasMore(false)
    } finally {
      setLoadingMore(false)
    }
  }, [category.slug, channels.length, hasMore, loadingMore])

  // Load more when scroll reaches end
  const handleScroll = useCallback(() => {
    const el = scrollRef.current
    if (!el || !hasMore || loadingMore) return
    if (el.scrollLeft + el.clientWidth >= el.scrollWidth - 200) {
      loadMore()
    }
  }, [hasMore, loadingMore, loadMore])

  const isVirtual = category.slug.startsWith('__')

  return (
    <section className="animate-fade-in">
      {/* Row header */}
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          {isActive && !isVirtual && (
            <div className="w-1 h-5 rounded-full bg-gradient-to-b from-violet-400 to-violet-700" />
          )}
          {isVirtual && (
            <div className="w-1 h-5 rounded-full bg-gradient-to-b from-emerald-400 to-emerald-700" />
          )}
          <h2 className={`text-sm font-bold transition-colors ${
            isActive && !isVirtual ? 'text-violet-300'
            : isVirtual ? 'text-emerald-300'
            : 'text-ink-300'
          }`}>
            {category.title}
          </h2>
          <span className="text-xs text-ink-700 font-mono">
            {channels.length}{hasMore ? '+' : ''}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          {hasMore && !loadingMore && (
            <button
              onClick={loadMore}
              className="text-[11px] text-violet-400 hover:text-violet-300 transition-colors font-medium mr-1"
            >
              Ver mais
            </button>
          )}
          {loadingMore && (
            <div className="w-3.5 h-3.5 rounded-full border-2 border-violet-500 border-t-transparent animate-spin mr-1.5" />
          )}
          <button
            onClick={() => scroll('left')}
            className="w-6 h-6 rounded-md bg-bg-elevated border border-ink-800 flex items-center justify-center
                       text-ink-500 hover:text-violet-300 hover:border-violet-700/50 transition-all text-xs"
          >
            ‹
          </button>
          <button
            onClick={() => scroll('right')}
            className="w-6 h-6 rounded-md bg-bg-elevated border border-ink-800 flex items-center justify-center
                       text-ink-500 hover:text-violet-300 hover:border-violet-700/50 transition-all text-xs"
          >
            ›
          </button>
        </div>
      </div>

      {/* Scrollable row */}
      <div
        ref={scrollRef}
        className="channels-scroll"
        onScroll={handleScroll}
      >
        {channels.map(channel => (
          <ChannelCard key={channel.id} channel={channel} onPlay={onPlay} />
        ))}

        {/* Loading skeleton cards */}
        {loadingMore && (
          <>
            {[1, 2, 3].map(i => (
              <div key={i} className="skeleton w-44 h-44 rounded-xl flex-shrink-0" />
            ))}
          </>
        )}

        <div className="w-1 flex-shrink-0" />
      </div>
    </section>
  )
}
