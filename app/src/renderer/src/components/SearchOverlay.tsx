import { useState, useEffect, useRef, useCallback } from 'react'
import type { Channel } from '@/types'
import { fetchChannels } from '@/api/client'
import { useAppContext } from '@/context/AppContext'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'

interface Props {
  onClose: () => void
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void
}

export default function SearchOverlay({ onClose, onPlay }: Props) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Channel[]>([])
  const [loading, setLoading] = useState(false)
  const [total, setTotal] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  const search = useCallback(async (q: string) => {
    if (!q.trim()) {
      setResults([])
      setTotal(0)
      return
    }
    setLoading(true)
    try {
      const res = await fetchChannels({ q: q.trim(), limit: 60 })
      if (res.ok) {
        setResults(res.channels)
        setTotal(res.total)
      }
    } catch {
      setResults([])
      setTotal(0)
    } finally {
      setLoading(false)
    }
  }, [])

  const handleChange = (v: string) => {
    setQuery(v)
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => search(v), 280)
  }

  const handlePlay = (channel: Channel, mode: 'inline' | 'mpv' = 'inline') => {
    onPlay(channel, mode)
    onClose()
  }

  return (
    <div
      className="fixed inset-0 z-50 bg-bg-base/95 backdrop-blur-md flex flex-col animate-fade-in"
      onClick={(e) => { if (e.target === e.currentTarget) onClose() }}
    >
      {/* Search bar */}
      <div className="flex items-center gap-4 px-6 py-5 border-b border-violet-600/15 flex-shrink-0">
        <span className="text-violet-400 text-lg">🔍</span>
        <input
          ref={inputRef}
          type="text"
          placeholder="Buscar canais, grupos, fontes..."
          value={query}
          onChange={e => handleChange(e.target.value)}
          className="flex-1 bg-transparent text-lg text-ink-100 placeholder:text-ink-600
                     focus:outline-none caret-violet-400"
        />
        {loading && (
          <div className="w-4 h-4 rounded-full border-2 border-violet-500 border-t-transparent animate-spin" />
        )}
        <button
          onClick={onClose}
          className="text-ink-500 hover:text-ink-200 transition-colors text-sm border border-ink-700 rounded px-2 py-1 font-mono"
        >
          ESC
        </button>
      </div>

      {/* Results */}
      <div className="flex-1 overflow-y-auto px-6 py-4">
        {query.trim() && !loading && results.length === 0 && (
          <div className="text-center py-16 text-ink-600">
            <div className="text-3xl mb-3">◎</div>
            <div>Nenhum canal encontrado para "{query}"</div>
          </div>
        )}

        {results.length > 0 && (
          <>
            <div className="text-xs text-ink-600 mb-3 font-mono">
              {total > 60 ? `60+ de ${total}` : total} resultado{total !== 1 ? 's' : ''}
            </div>

            <div className="grid grid-cols-1 gap-1">
              {results.map(channel => (
                <SearchResult
                  key={channel.id}
                  channel={channel}
                  query={query}
                  onPlay={handlePlay}
                />
              ))}
            </div>
          </>
        )}

        {!query.trim() && (
          <div className="text-center py-16 text-ink-600">
            <div className="text-4xl mb-3 opacity-40">🔍</div>
            <div className="text-sm">Digite para buscar entre todos os canais</div>
            <div className="text-xs mt-1 text-ink-700">
              Pressione <kbd className="border border-ink-700 rounded px-1 font-mono">ESC</kbd> para fechar
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

interface ResultProps {
  channel: Channel
  query: string
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void
}

function SearchResult({ channel, query, onPlay }: ResultProps) {
  const { isFavorite, toggleFavorite, mpvAvailable } = useAppContext()
  const fav = isFavorite(channel.id)

  const highlight = (text: string) => {
    if (!query.trim()) return text
    const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    const re = new RegExp(`(${escaped})`, 'gi')
    const normalized = query.trim().toLowerCase()
    const parts = text.split(re)
    return parts.map((p, i) =>
      p.toLowerCase() === normalized
        ? <mark key={i} className="bg-violet-500/30 text-violet-200 rounded px-0.5 not-italic">{p}</mark>
        : p
    )
  }

  return (
    <div
      role="button"
      tabIndex={0}
      aria-label={`Reproduzir ${channel.title}`}
      className="flex items-center gap-4 px-3 py-3 rounded-xl hover:bg-bg-elevated cursor-pointer
                 transition-all duration-150 group border border-transparent hover:border-violet-600/10
                 focus:outline-none focus:ring-2 focus:ring-violet-500/35"
      onClick={() => onPlay(channel)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onPlay(channel)
        }
      }}
    >
      {/* Logo */}
      <div className="w-12 h-12 rounded-lg overflow-hidden border border-violet-600/15 flex-shrink-0">
        <ChannelLogo channel={channel} className="w-full h-full" />
      </div>

      {/* Info */}
      <div className="flex-1 min-w-0">
        <div className="font-medium text-ink-100 text-sm group-hover:text-white transition-colors truncate">
          {highlight(channel.title)}
        </div>
        {channel.group && (
          <div className="text-xs text-ink-500 truncate">{highlight(channel.group)}</div>
        )}
      </div>

      {/* Badges */}
      <div className="flex items-center gap-2 flex-shrink-0">
        <QualityBadge quality={channel.quality} />
        {channel.source && (
          <span className="text-[10px] font-mono text-ink-600 hidden md:block">{channel.source}</span>
        )}
      </div>

      {/* Actions */}
      <div className="flex gap-1.5 opacity-0 group-hover:opacity-100 transition-opacity">
        <button
          onClick={e => { e.stopPropagation(); toggleFavorite(channel) }}
          title={fav ? 'Remover favorito' : 'Favoritar'}
          aria-label={fav ? `Remover ${channel.title} dos favoritos` : `Adicionar ${channel.title} aos favoritos`}
          className={`flex h-7 w-7 items-center justify-center rounded-md border text-xs transition-all focus:outline-none focus:ring-2 focus:ring-red-500/30
            ${fav ? 'text-red-400 border-red-500/40 bg-red-500/15' : 'text-ink-500 border-ink-700 bg-bg-elevated hover:text-red-400'}`}
        >
          {fav ? '♥' : '♡'}
        </button>
        <button
          onClick={e => { e.stopPropagation(); onPlay(channel, 'inline') }}
          aria-label={`Reproduzir ${channel.title} no player interno`}
          className="flex h-7 w-7 items-center justify-center rounded-md bg-violet-600/80 text-xs text-white transition-colors hover:bg-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-500/35"
        >
          ▶
        </button>
        {mpvAvailable && (
          <button
            onClick={e => { e.stopPropagation(); onPlay(channel, 'mpv') }}
            title="Abrir no mpv"
            aria-label={`Abrir ${channel.title} no mpv`}
            className="flex h-7 w-7 items-center justify-center rounded-md border border-ink-700 bg-bg-elevated text-xs text-ink-400 transition-colors hover:text-emerald-400 focus:outline-none focus:ring-2 focus:ring-emerald-500/30"
          >
            ⧉
          </button>
        )}
      </div>
    </div>
  )
}
