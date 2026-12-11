import { ExternalLink, Heart, Play, Search, SearchX, X } from 'lucide-react'
import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import type { Channel } from '@/types'
import { fetchChannels } from '@/api/client'
import { useAppContext } from '@/context/AppContext'
import { channelToGroup } from '@/lib/groups'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import { friendlySourceName } from '@/lib/display'

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'textarea:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

function getFocusableElements(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
    .filter(el => el.tabIndex >= 0)
    // Hide elements that are not rendered (display:none, etc.)
    .filter(el => el.getClientRects().length > 0)
}

interface Props {
  onClose: () => void
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void
}

export default function SearchOverlay({ onClose, onPlay }: Props) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const hasNativeTitleBar = Boolean(window.electron)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Channel[]>([])
  const [loading, setLoading] = useState(false)
  const [total, setTotal] = useState(0)
  const [activeIndex, setActiveIndex] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const requestSeqRef = useRef(0)
  const prevActiveRef = useRef<HTMLElement | null>(null)
  const restoreFocusRef = useRef(true)
  const composingRef = useRef(false)
  const hintId = 'search-hint'
  const listboxId = 'search-results'
  const srStatus = loading
    ? 'Buscando canais…'
    : query.trim()
      ? (total === 0
        ? 'Nenhum resultado.'
        : `${total > 60 ? `60+ de ${total}` : total} resultado${total !== 1 ? 's' : ''}.`)
      : ''

  useEffect(() => {
    prevActiveRef.current = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null
    inputRef.current?.focus()
  }, [])

  useEffect(() => {
    return () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current)
        timerRef.current = null
      }
      // Restore focus to wherever the user was before opening the overlay.
      if (restoreFocusRef.current) prevActiveRef.current?.focus()
    }
  }, [])

  const search = useCallback(async (q: string) => {
    const seq = ++requestSeqRef.current
    if (!q.trim()) {
      setResults([])
      setTotal(0)
      setActiveIndex(0)
      setLoading(false)
      return
    }
    setLoading(true)
    try {
      const res = await fetchChannels({ q: q.trim(), limit: 60 })
      if (requestSeqRef.current !== seq) return
      if (res.ok) {
        setResults(res.channels)
        setTotal(res.total)
        setActiveIndex(0)
      }
    } catch {
      if (requestSeqRef.current !== seq) return
      setResults([])
      setTotal(0)
      setActiveIndex(0)
    } finally {
      if (requestSeqRef.current === seq) setLoading(false)
    }
  }, [])

  const handleChange = (v: string) => {
    setQuery(v)
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => search(v), 280)
  }

  const handlePlay = useCallback((channel: Channel, mode: 'inline' | 'mpv' = 'inline') => {
    // Don't steal focus back from the player when a result is selected.
    restoreFocusRef.current = false
    onPlay(channel, mode)
    onClose()
  }, [onClose, onPlay])

  // Keyboard: ESC closes; arrows navigate; Enter plays; Cmd/Ctrl+Enter opens in mpv.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      // While an IME is composing text, let it handle arrows/enter/escape.
      if (e.isComposing || composingRef.current || e.key === 'Process') return

      const t = e.target
      // Avoid hijacking regular typing, but keep navigation keys working.
      if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement) {
        if (!['Escape', 'ArrowDown', 'ArrowUp', 'Enter'].includes(e.key)) return
      }

      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
        return
      }

      if (e.key === 'ArrowDown') {
        if (results.length === 0) return
        e.preventDefault()
        setActiveIndex((i) => (i + 1) % results.length)
        if (document.activeElement === inputRef.current) {
          // Keep focus in the input while navigating.
          inputRef.current?.focus()
        }
        return
      }

      if (e.key === 'ArrowUp') {
        if (results.length === 0) return
        e.preventDefault()
        setActiveIndex((i) => (i - 1 + results.length) % results.length)
        if (document.activeElement === inputRef.current) {
          inputRef.current?.focus()
        }
        return
      }

      if (e.key === 'Enter') {
        // When focus is not on the search input, let the focused element handle Enter.
        if (document.activeElement && document.activeElement !== inputRef.current) return
        const channel = results[activeIndex]
        if (!channel) return
        e.preventDefault()
        const wantsMpv = (e.ctrlKey || e.metaKey)
        handlePlay(channel, wantsMpv ? 'mpv' : 'inline')
      }
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [activeIndex, handlePlay, onClose, results])

  useEffect(() => {
    const el = document.getElementById(`search-result-${activeIndex}`)
    el?.scrollIntoView({ block: 'nearest' })
  }, [activeIndex])

  // Começa abaixo da TitleBar: cobrindo-a, a busca escondia os botões e a área
  // de arrastar da janela no Electron.
  return (
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby="search-title"
      tabIndex={-1}
      aria-busy={loading}
      className="fixed inset-x-0 bottom-0 top-[calc(3rem+var(--safe-top))] z-50 flex flex-col bg-bg-base/95 pb-safe px-safe backdrop-blur-md animate-fade-in"
      onClick={(e) => { if (e.target === e.currentTarget) onClose() }}
      onKeyDown={(e) => {
        if (e.key !== 'Tab') return
        const root = dialogRef.current
        if (!root) return

        const focusables = getFocusableElements(root)
        if (focusables.length === 0) {
          e.preventDefault()
          root.focus()
          return
        }

        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        const active = document.activeElement instanceof HTMLElement ? document.activeElement : null

        if (!active || !root.contains(active)) {
          e.preventDefault()
          ;(e.shiftKey ? last : first).focus()
          return
        }

        if (e.shiftKey) {
          if (active === first || active === root) {
            e.preventDefault()
            last.focus()
          }
        } else {
          if (active === last) {
            e.preventDefault()
            first.focus()
          }
        }
      }}
    >
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">{srStatus}</div>
      {hasNativeTitleBar && (
        // O modal cobre a TitleBar. Reserva sua própria faixa para os controles
        // nativos, para o botão ESC nunca ficar por baixo de minimizar/fechar.
        <div
          data-testid="native-titlebar-spacer"
          aria-hidden="true"
          className="drag-region h-12 flex-shrink-0 border-b border-white/[0.08] bg-[#0B0B12]"
        />
      )}
      {/* Search bar */}
      <div className="flex flex-shrink-0 items-center gap-3 border-b border-violet-600/15 px-[var(--page-pad)] py-4 sm:gap-4 sm:py-5">
        <h2 id="search-title" className="sr-only">Buscar canais</h2>
        <Search size={20} className="text-violet-400" aria-hidden="true" />
        <input
          ref={inputRef}
          type="text"
          aria-label="Buscar por canal, grupo ou fonte"
          aria-describedby={hintId}
          aria-controls={listboxId}
          placeholder="Buscar canais, grupos, fontes..."
          value={query}
          onChange={e => handleChange(e.target.value)}
          onCompositionStart={() => { composingRef.current = true }}
          onCompositionEnd={() => { composingRef.current = false }}
          className="flex-1 bg-transparent text-lg text-ink-100 placeholder:text-ink-500
                     focus:outline-none caret-violet-400"
        />
        {loading && (
          <div className="w-4 h-4 rounded-full border-2 border-violet-500 border-t-transparent animate-spin" />
        )}
        <button
          onClick={onClose}
          className="flex min-h-11 min-w-11 items-center justify-center rounded border border-ink-700 px-3 py-2 font-mono text-sm text-ink-500 transition-colors hover:text-ink-200 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
          aria-label="Fechar busca"
        >
          <span className="touch-hide">ESC</span>
          <X size={18} className="hidden [@media(hover:none)]:block" aria-hidden="true" />
        </button>
      </div>

      <div id={hintId} className="touch-hide px-[var(--page-pad)] pt-3 text-[11px] text-ink-500">
        <span className="font-mono">↑↓</span> navegar · <span className="font-mono">Enter</span> reproduzir · <span className="font-mono">Ctrl/⌘+Enter</span> mpv · <span className="font-mono">ESC</span> fechar
      </div>

      {/* Results */}
      <div className="flex-1 overflow-y-auto px-[var(--page-pad)] py-4">
        {query.trim() && !loading && results.length === 0 && (
          <div className="text-center py-16 text-ink-500">
            <SearchX size={36} className="mx-auto mb-3" aria-hidden="true" />
            <div>Nenhum canal encontrado para "{query}"</div>
          </div>
        )}

        {results.length > 0 && (
          <>
            <div className="text-xs text-ink-500 mb-3 font-mono">
              {total > 60 ? `60+ de ${total}` : total} resultado{total !== 1 ? 's' : ''}
            </div>

            <div
              id={listboxId}
              aria-label="Resultados de busca"
              className="grid grid-cols-1 gap-1"
            >
              {results.map((channel, i) => (
                <SearchResult
                  key={channel.id}
                  id={`search-result-${i}`}
                  channel={channel}
                  query={query}
                  active={channel.id === results[activeIndex]?.id}
                  onSetActive={() => setActiveIndex(i)}
                  onPlay={handlePlay}
                />
              ))}
            </div>
          </>
        )}

        {!query.trim() && (
          <div className="text-center py-16 text-ink-500">
            <div className="text-4xl mb-3 opacity-40">🔍</div>
            <div className="text-sm">Digite para buscar entre todos os canais</div>
            <div className="text-xs mt-1 text-ink-500">
              Pressione <kbd className="border border-ink-700 rounded px-1 font-mono">ESC</kbd> para fechar
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

interface ResultProps {
  id: string
  channel: Channel
  query: string
  active: boolean
  onSetActive?: () => void
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void
}

function SearchResult({ id, channel, query, active, onSetActive, onPlay }: ResultProps) {
  const { isFavorite, toggleFavorite, mpvAvailable } = useAppContext()
  // A busca devolve variantes avulsas: o favorito fica pelo id da variante e o
  // backend o resolve para o grupo atual na tela de favoritos.
  const group = useMemo(() => channelToGroup(channel), [channel])
  const fav = isFavorite(group)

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
      id={id}
      role="button"
      tabIndex={0}
      aria-label={`Reproduzir ${channel.title}`}
      className={`flex min-h-16 items-center gap-4 rounded-xl px-3 py-3 cursor-pointer
        transition-all duration-150 group border focus:outline-none focus:ring-2 focus:ring-violet-500/35
        ${active
          ? 'border-violet-400/25 bg-violet-400/10'
          : 'border-transparent hover:border-violet-600/10 hover:bg-bg-elevated'
      }`}
      onClick={() => onPlay(channel)}
      onMouseEnter={onSetActive}
      onFocus={onSetActive}
      onKeyDown={(event) => {
        if (event.currentTarget !== event.target) return
        if (event.key === 'Enter') {
          event.preventDefault()
          const wantsMpv = (event.ctrlKey || event.metaKey)
          if (wantsMpv && mpvAvailable) {
            onPlay(channel, 'mpv')
          } else {
            onPlay(channel, 'inline')
          }
        }
        if (event.key === ' ') {
          event.preventDefault()
          onPlay(channel, 'inline')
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
          <span className="text-[10px] font-mono text-ink-500 hidden md:block" title={channel.source}>{friendlySourceName(channel.source)}</span>
        )}
      </div>

      {/* Actions */}
      <div className="touch-visible-actions flex gap-1.5 opacity-100 transition-opacity sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100">
        <button
          type="button"
          onClick={e => { e.stopPropagation(); toggleFavorite(group) }}
          title={fav ? 'Remover favorito' : 'Favoritar'}
          aria-label={fav ? `Remover ${channel.title} dos favoritos` : `Adicionar ${channel.title} aos favoritos`}
          aria-pressed={fav ? 'true' : 'false'}
          className={`flex h-11 w-11 items-center justify-center rounded-md border text-sm transition-all focus:outline-none focus:ring-2 focus:ring-red-500/30
            ${fav ? 'text-red-400 border-red-500/40 bg-red-500/15' : 'text-ink-500 border-ink-700 bg-bg-elevated hover:text-red-400'}`}
        >
          <Heart size={16} fill={fav ? 'currentColor' : 'none'} aria-hidden="true" />
        </button>
        <button
          type="button"
          onClick={e => { e.stopPropagation(); onPlay(channel, 'inline') }}
          aria-label={`Reproduzir ${channel.title} no player interno`}
          // No toque a linha inteira já toca; o botão só tira espaço do título.
          className="touch-hide flex h-11 w-11 items-center justify-center rounded-md bg-violet-600/80 text-sm text-white transition-colors hover:bg-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-500/35"
        >
          <Play size={15} fill="currentColor" aria-hidden="true" />
        </button>
        {mpvAvailable && (
          <button
            type="button"
            onClick={e => { e.stopPropagation(); onPlay(channel, 'mpv') }}
            title="Abrir no mpv"
            aria-label={`Abrir ${channel.title} no mpv`}
            className="touch-hide flex h-11 w-11 items-center justify-center rounded-md border border-ink-700 bg-bg-elevated text-sm text-ink-400 transition-colors hover:text-emerald-400 focus:outline-none focus:ring-2 focus:ring-emerald-500/30"
          >
            <ExternalLink size={15} aria-hidden="true" />
          </button>
        )}
      </div>
    </div>
  )
}
