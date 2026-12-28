import { ChevronRight, ExternalLink, Film, Heart, Play, Puzzle, Radio, Search, SearchX, Tv2, X } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useState, useEffect, useLayoutEffect, useMemo, useRef, useCallback } from 'react'
import type { Channel, ChannelGroup, ChannelVariant, VodItem, VodSeries } from '@/types'
import { fetchChannelGroups, fetchVodMovies, fetchVodSeries, listImage, searchAddons } from '@/api/client'
import type { AddonItem, AddonMiss, AddonSearchRow } from '@/api/client'
import { useAppContext } from '@/context/AppContext'
import { missText, retrySearch } from '@/lib/addonMisses'
import AddonNotice from './AddonNotice'
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import CountryBadge from './CountryBadge'
import { countryName } from '@/lib/country'
import { stripFlags } from '@/lib/display'
import { useViewportInset } from '@/lib/keyboardInset'
import { tmdbImage, vodPlayback } from '@/lib/vod'

/** Resultados por pedido; "Carregar mais" busca a página seguinte. */
export const SEARCH_PAGE_SIZE = 60

const SECTIONS = { anime: 'Animes', dorama: 'Doramas', novela: 'Novelas', novelinha: 'Novelinhas', desenho: 'Desenhos' } as const
type Section = keyof typeof SECTIONS
export type SearchScope = 'live' | 'movies' | 'series' | Section

const SCOPES: { id: SearchScope; label: string; icon: LucideIcon; placeholder: string }[] = [
  { id: 'live', label: 'Ao vivo', icon: Radio, placeholder: 'Buscar canais ao vivo' },
  { id: 'movies', label: 'Filmes', icon: Film, placeholder: 'Buscar filmes' },
  { id: 'series', label: 'Séries', icon: Tv2, placeholder: 'Buscar séries' },
  ...(Object.keys(SECTIONS) as Section[]).map(id => ({ id, label: SECTIONS[id], icon: Film, placeholder: `Buscar ${SECTIONS[id].toLowerCase()}` })),
]

/** Uma linha de resultado, igual para canal, filme, série e título de addon. */
type Hit =
  | { kind: 'live'; id: string; title: string; group: ChannelGroup }
  | { kind: 'movie'; id: string; title: string; item: VodItem }
  | { kind: 'series'; id: string; title: string; series: VodSeries }
  /** Título de um addon: abre a ficha dele no Cinema, com as fontes. */
  | { kind: 'addon'; id: string; title: string; item: AddonItem; addonName: string; rowName: string }

type AddonRows = AddonSearchRow[]

/** A busca dos addons exige ao menos duas letras (o servidor recusa menos). */
const ADDON_MIN_QUERY = 2

/** Escopo em que um título de addon aparece, pelo tipo do item. */
function addonScope(type: string, section?: string): SearchScope {
  if (Object.hasOwn(SECTIONS, type)) return type as Section
  if (section && Object.hasOwn(SECTIONS, section) && (type === 'movie' || type === 'series')) return section as Section
  if (type === 'tv' || type === 'channel' || type === 'radio') return 'live'
  return type === 'movie' ? 'movies' : 'series'
}

const ADDON_TYPE_LABEL: Record<string, string> = { movie: 'Filme', series: 'Série', tv: 'Canal', channel: 'Canal', anime: 'Anime', dorama: 'Dorama', novela: 'Novela', novelinha: 'Novelinha', desenho: 'Desenho' }

/**
 * Os títulos que os addons acharam, no escopo pedido. O mesmo título vindo de
 * dois addons aparece duas vezes, cada um com o nome do seu addon: é o que diz
 * de onde ele vem. Repetição dentro do mesmo addon (a mesma busca em duas
 * fileiras) sai uma vez só.
 */
function addonHitsFor(rows: AddonRows, scope: SearchScope): Hit[] {
  const hits: Hit[] = []
  const seen = new Set<string>()
  for (const row of rows) {
    for (const item of row.items) {
      const id = `${row.addon}/${item.type}/${item.id}`
      if (addonScope(item.type, row.section) !== scope || seen.has(id)) continue
      seen.add(id)
      hits.push({ kind: 'addon', id, title: item.name, item, addonName: row.addon_name, rowName: row.name })
    }
  }
  return hits
}

interface Page { hits: Hit[]; total: number; fetched: number }

async function fetchPage(scope: SearchScope, q: string, offset: number): Promise<Page | null> {
  const options = { q, limit: SEARCH_PAGE_SIZE, offset }
  if (scope === 'live') {
    const res = await fetchChannelGroups(options)
    if (!res.ok) return null
    return {
      hits: res.groups.map(group => ({ kind: 'live', id: group.key, title: stripFlags(group.display_name), group })),
      total: res.total,
      fetched: res.groups.length,
    }
  }
  if (scope !== 'movies' && scope !== 'series') {
    // Paginação única: primeiro filmes, depois séries. Cada página respeita o limite.
    const movies = await fetchVodMovies({ ...options, section: scope })
    const count = movies.available ? movies.total : 0
    const items = movies.available ? movies.items : []
    const series = await fetchVodSeries({ ...options, section: scope, offset: Math.max(0, offset - count), limit: Math.max(1, SEARCH_PAGE_SIZE - items.length) })
    const shows = series.available && offset + items.length >= count ? series.items.slice(0, SEARCH_PAGE_SIZE - items.length) : []
    return {
      hits: [
        ...items.map((item): Hit => ({ kind: 'movie', id: item.id, title: item.title, item })),
        ...shows.map((item): Hit => ({ kind: 'series', id: item.id, title: item.title, series: item })),
      ],
      total: count + (series.available ? series.total : 0),
      fetched: items.length + shows.length,
    }
  }
  if (scope === 'movies') {
    const res = await fetchVodMovies(options)
    if (!res.ok || !res.available) return null
    return {
      hits: res.items.map(item => ({ kind: 'movie', id: item.id, title: item.title, item })),
      total: res.total,
      fetched: res.items.length,
    }
  }
  const res = await fetchVodSeries(options)
  if (!res.ok || !res.available) return null
  return {
    hits: res.items.map(series => ({ kind: 'series', id: series.id, title: series.title, series })),
    total: res.total,
    fetched: res.items.length,
  }
}

const ADDON_SECTION_ID = 'search-addon-results'

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'textarea:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

const isTouchOnly = (): boolean =>
  typeof window.matchMedia === 'function' && Boolean(window.matchMedia('(hover: none)')?.matches)

function getFocusableElements(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
    .filter(el => el.tabIndex >= 0)
    // Hide elements that are not rendered (display:none, etc.)
    .filter(el => el.getClientRects().length > 0)
}

interface Props {
  onClose: () => void
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  /** Série escolhida: quem lista temporadas e episódios é o Cinema. */
  onOpenSeries?: (series: VodSeries) => void
  /** Título de addon escolhido: a ficha, com episódios e fontes, é a do Cinema. */
  onOpenAddonTitle?: (item: AddonItem) => void
}

/**
 * Busca única do Hub. Um campo e três escopos (Ao vivo, Filmes, Séries) no
 * lugar das buscas separadas da grade e do Cinema. No Ao vivo o resultado é o
 * card do canal, como na grade: várias fontes do mesmo canal numa linha só.
 *
 * Os addons do usuário respondem à mesma busca. O que eles acham vem depois do
 * catálogo próprio, numa seção só, e cada linha diz de qual addon veio.
 */
export default function SearchOverlay({ onClose, onPlay, onOpenSeries, onOpenAddonTitle }: Props) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const [query, setQuery] = useState('')
  const [scope, setScope] = useState<SearchScope>('live')
  const [results, setResults] = useState<Hit[]>([])
  const [loading, setLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [total, setTotal] = useState(0)
  // Itens já pedidos ao servidor (base da paginação).
  const [fetched, setFetched] = useState(0)
  const [activeIndex, setActiveIndex] = useState(0)
  // O que os addons acharam para o texto atual, em todos os escopos: trocar de
  // escopo só filtra, sem perguntar aos addons de novo.
  const [addonRows, setAddonRows] = useState<AddonRows>([])
  // ADD-24: addons que passaram do prazo ou falharam nesta busca.
  const [addonMisses, setAddonMisses] = useState<AddonMiss[]>([])
  const [addonLoading, setAddonLoading] = useState(false)
  const addonQueryRef = useRef('')
  const addonSeqRef = useRef(0)
  const addonHits = useMemo(() => addonHitsFor(addonRows, scope), [addonRows, scope])
  const missesHere = useMemo(
    () => addonMisses.filter(miss => miss.catalogs.some(catalog => addonScope(catalog.type, catalog.section) === scope)),
    [addonMisses, scope],
  )
  // Catálogo próprio primeiro, addons depois: as setas percorrem os dois.
  const hits = useMemo(() => [...results, ...addonHits], [results, addonHits])
  const inputRef = useRef<HTMLInputElement>(null)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const requestSeqRef = useRef(0)
  const prevActiveRef = useRef<HTMLElement | null>(null)
  const restoreFocusRef = useRef(true)
  const composingRef = useRef(false)
  const inset = useViewportInset()
  const hintId = 'search-hint'
  const listboxId = 'search-results'
  const scopeInfo = SCOPES.find(item => item.id === scope) ?? SCOPES[0]
  // O servidor conta canais; cada edição separada (BR/US) soma uma linha.
  const shownTotal = total + Math.max(0, results.length - fetched)
  const countLabel = results.length < shownTotal
    ? `${results.length} de ${shownTotal} resultados`
    : `${shownTotal} resultado${shownTotal !== 1 ? 's' : ''}`
  const addonLabel = `${addonHits.length} nos seus addons`
  const busy = loading || addonLoading
  const srStatus = busy
    ? 'Buscando…'
    : query.trim()
      ? (hits.length === 0
          ? 'Nenhum resultado.'
          : [total > 0 ? countLabel : '', addonHits.length > 0 ? addonLabel : ''].filter(Boolean).join(', ') + '.')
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

  /** Pergunta aos addons uma vez por texto; o escopo só filtra a resposta. */
  const searchInAddons = useCallback(async (text: string) => {
    if (text === addonQueryRef.current) return
    addonQueryRef.current = text
    const seq = ++addonSeqRef.current
    setAddonRows([])
    setAddonMisses([])
    if (text.length < ADDON_MIN_QUERY) {
      setAddonLoading(false)
      return
    }
    setAddonLoading(true)
    try {
      const res = await searchAddons(text)
      if (addonSeqRef.current !== seq) return
      setAddonRows(res.ok ? res.rows ?? [] : [])
      setAddonMisses(res.unanswered ?? [])
    } catch {
      /* sem addons, servidor antigo ou addon fora do ar: fica só o catálogo */
    } finally {
      if (addonSeqRef.current === seq) setAddonLoading(false)
    }
  }, [])

  /** Pergunta de novo só a quem faltou; o que já veio fica na tela. */
  const retryAddons = async () => {
    const seq = addonSeqRef.current
    const again = await retrySearch(addonMisses, addonQueryRef.current)
    if (addonSeqRef.current !== seq) return
    setAddonRows(rows => [...rows, ...again.rows])
    setAddonMisses(again.misses)
  }

  const search = useCallback(async (q: string, where: SearchScope) => {
    const seq = ++requestSeqRef.current
    void searchInAddons(q.trim())
    const clear = () => {
      setResults([])
      setTotal(0)
      setFetched(0)
      setActiveIndex(0)
    }
    setLoadingMore(false)
    if (!q.trim()) {
      clear()
      setLoading(false)
      return
    }
    setLoading(true)
    try {
      const page = await fetchPage(where, q.trim(), 0)
      if (requestSeqRef.current !== seq) return
      if (page) {
        setResults(page.hits)
        setTotal(page.total)
        setFetched(page.fetched)
        setActiveIndex(0)
      }
    } catch {
      if (requestSeqRef.current !== seq) return
      clear()
    } finally {
      if (requestSeqRef.current === seq) setLoading(false)
    }
  }, [searchInAddons])

  const loadMore = useCallback(async () => {
    if (loading || loadingMore || fetched >= total) return
    const seq = requestSeqRef.current
    setLoadingMore(true)
    try {
      const page = await fetchPage(scope, query.trim(), fetched)
      if (requestSeqRef.current !== seq) return
      if (page) {
        // O servidor pode repetir um item entre páginas quando o catálogo muda.
        setResults(previous => {
          const known = new Set(previous.map(hit => hit.id))
          return [...previous, ...page.hits.filter(hit => !known.has(hit.id))]
        })
        setTotal(page.total)
        setFetched(fetched + page.fetched)
      }
      // Página vazia: o total encolheu; para de oferecer "carregar mais".
      if (!page || page.fetched === 0) setTotal(current => Math.min(current, fetched))
    } catch {
      /* a lista já carregada continua em tela */
    } finally {
      if (requestSeqRef.current === seq) setLoadingMore(false)
    }
  }, [fetched, loading, loadingMore, query, scope, total])

  const handleChange = (v: string) => {
    setQuery(v)
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => search(v, scope), 280)
  }

  const changeScope = (next: SearchScope) => {
    if (next === scope) return
    setResults([])
    setTotal(0)
    setActiveIndex(0)
    setScope(next)
    if (timerRef.current) clearTimeout(timerRef.current)
    void search(query, next)
  }

  const activate = useCallback((hit: Hit, mode: 'inline' | 'mpv' = 'inline') => {
    // Don't steal focus back from the player when a result is selected.
    restoreFocusRef.current = false
    if (hit.kind === 'live') {
      const { group } = hit
      // O player mostra o nome do card, não o título de cada fonte.
      const named = (variant: ChannelVariant): ChannelVariant => ({ ...variant, card_name: group.display_name })
      onPlay(named(group.primary), mode, group.variant_count > 1 ? group.variants.map(named) : undefined)
    } else if (hit.kind === 'movie') {
      const [channel, variants] = vodPlayback(hit.item, 'movie')
      if (variants) onPlay(channel, mode, variants)
      else onPlay(channel, mode)
    } else if (hit.kind === 'addon') {
      onOpenAddonTitle?.(hit.item)
    } else {
      onOpenSeries?.(hit.series)
    }
    onClose()
  }, [onClose, onOpenAddonTitle, onOpenSeries, onPlay])

  // A tecla seguinte precisa enxergar a mesma lista e seleção já exibidas,
  // mesmo quando catálogo e addons respondem em momentos diferentes.
  useLayoutEffect(() => {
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
        if (hits.length === 0) return
        e.preventDefault()
        setActiveIndex((i) => (i + 1) % hits.length)
        if (document.activeElement === inputRef.current) {
          // Keep focus in the input while navigating.
          inputRef.current?.focus()
        }
        return
      }

      if (e.key === 'ArrowUp') {
        if (hits.length === 0) return
        e.preventDefault()
        setActiveIndex((i) => (i - 1 + hits.length) % hits.length)
        if (document.activeElement === inputRef.current) {
          inputRef.current?.focus()
        }
        return
      }

      if (e.key === 'Enter') {
        // When focus is not on the search input, let the focused element handle Enter.
        if (document.activeElement && document.activeElement !== inputRef.current) return
        // No toque, o "buscar" do teclado virtual só recolhe o teclado: tocar
        // o primeiro resultado sem a pessoa escolher era uma surpresa.
        if (isTouchOnly()) {
          e.preventDefault()
          inputRef.current?.blur()
          return
        }
        const hit = hits[activeIndex]
        if (!hit) return
        e.preventDefault()
        const wantsMpv = (e.ctrlKey || e.metaKey)
        activate(hit, wantsMpv ? 'mpv' : 'inline')
      }
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [activeIndex, activate, hits, onClose])

  useEffect(() => {
    const el = document.getElementById(`search-result-${activeIndex}`)
    el?.scrollIntoView({ block: 'nearest' })
  }, [activeIndex])

  // Começa abaixo da TitleBar: cobrindo-a, a busca escondia os botões e a área
  // de arrastar da janela no Electron. Com o teclado virtual aberto, o painel
  // continua cobrindo a tela e só o conteúdo recua a altura dele: encolhido
  // até o teclado, sobrava uma faixa no Safari do iOS (a barra de acessórios
  // do teclado é translúcida) por onde a página de baixo aparecia.
  return (
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby="search-title"
      tabIndex={-1}
      aria-busy={busy}
      data-keyboard={inset.bottom > 0 ? 'open' : undefined}
      style={inset.bottom > 0 || inset.top > 0
        ? { top: `calc(var(--titlebar-height) + var(--safe-top) + ${inset.top}px)`, paddingBottom: inset.bottom }
        : undefined}
      className="fixed inset-x-0 bottom-0 top-[calc(var(--titlebar-height)+var(--safe-top))] z-50 flex flex-col bg-bg-base/95 pb-safe px-safe backdrop-blur-md animate-fade-in"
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
      {/* Search bar */}
      <div className="flex flex-shrink-0 items-center gap-3 px-[var(--page-pad)] pb-2 pt-4 sm:gap-4 sm:pt-5">
        <h2 id="search-title" className="sr-only">Buscar</h2>
        <Search size={20} className="flex-shrink-0 text-violet-400" aria-hidden="true" />
        <input
          ref={inputRef}
          type="text"
          inputMode="search"
          enterKeyHint="search"
          autoCapitalize="none"
          autoCorrect="off"
          autoComplete="off"
          spellCheck={false}
          aria-label="Buscar por canal, filme ou série"
          aria-describedby={hintId}
          aria-controls={listboxId}
          placeholder={scopeInfo.placeholder}
          value={query}
          onChange={e => handleChange(e.target.value)}
          onCompositionStart={() => { composingRef.current = true }}
          onCompositionEnd={() => { composingRef.current = false }}
          // `min-w-0`: a largura mínima do campo empurrava o botão de fechar
          // para fora da tela de 375 pt e espremia a lupa a zero.
          className="min-w-0 flex-1 bg-transparent text-lg text-ink-100 placeholder:text-ink-500
                     focus:outline-none caret-violet-400"
        />
        {query && (
          <button
            type="button"
            onClick={() => { handleChange(''); inputRef.current?.focus() }}
            className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-full text-ink-400 transition-colors hover:text-ink-100 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            aria-label="Limpar busca"
          >
            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-white/10"><X size={14} aria-hidden="true" /></span>
          </button>
        )}
        {busy && (
          <div className="h-4 w-4 flex-shrink-0 rounded-full border-2 border-violet-500 border-t-transparent animate-spin" />
        )}
        <button
          onClick={onClose}
          className="flex min-h-11 min-w-11 flex-shrink-0 items-center justify-center rounded border border-ink-700 px-3 py-2 font-mono text-sm text-ink-500 transition-colors hover:text-ink-200 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
          aria-label="Fechar busca"
        >
          <span className="touch-hide">ESC</span>
          {/* No toque o X já é o "limpar" do campo; aqui vai por extenso. */}
          <span className="hidden font-sans text-sm font-semibold text-ink-200 [@media(hover:none)]:inline">Fechar</span>
        </button>
      </div>

      <div
        role="group"
        aria-label="Onde buscar"
        className="flex flex-shrink-0 flex-wrap gap-2 border-b border-violet-600/15 px-[var(--page-pad)] pb-3"
      >
        {SCOPES.map(item => {
          const Icon = item.icon
          const on = item.id === scope
          return (
            <button
              key={item.id}
              type="button"
              aria-pressed={on}
              onClick={() => changeScope(item.id)}
              className={`inline-flex min-h-11 items-center gap-1.5 rounded-full border px-2 sm:px-3.5 text-sm font-bold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/40 ${
                on
                  ? 'border-violet-400/40 bg-violet-500/20 text-violet-100'
                  : 'border-white/10 text-ink-400 hover:border-white/20 hover:text-ink-200'
              }`}
            >
              <Icon className="hidden sm:block" size={15} aria-hidden="true" /> {item.label}
            </button>
          )
        })}
      </div>

      <div id={hintId} className="touch-hide px-[var(--page-pad)] pt-3 text-[11px] text-ink-500">
        <span className="font-mono">↑↓</span> navegar · <span className="font-mono">Enter</span> abrir · <span className="font-mono">Ctrl/⌘+Enter</span> mpv · <span className="font-mono">ESC</span> fechar
      </div>

      {/* Results */}
      <div
        className="flex-1 overflow-y-auto overscroll-contain px-[var(--page-pad)] py-4"
        // Tocar na lista recolhe o teclado virtual, que cobria os resultados.
        onTouchStart={() => { if (document.activeElement === inputRef.current) inputRef.current?.blur() }}
      >
        {query.trim() && !busy && hits.length === 0 && (
          <div className="text-center py-16 text-ink-500">
            <SearchX size={36} className="mx-auto mb-3" aria-hidden="true" />
            <div>Nada encontrado para "{query}" em {scopeInfo.label}</div>
          </div>
        )}

        {results.length > 0 && (
          <>
            <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-xs text-ink-500">
              <span>{countLabel}</span>
              {/* Com a lista do catálogo comprida, os addons ficam lá embaixo:
                  o atalho leva até eles. */}
              {addonHits.length > 0 && (
                <button
                  type="button"
                  onClick={() => document.getElementById(ADDON_SECTION_ID)?.scrollIntoView({ block: 'start' })}
                  className="rounded-full border border-violet-400/25 px-2.5 py-1 font-sans font-bold text-violet-200 transition hover:bg-violet-500/15 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/40 touch:min-h-11"
                >
                  {addonLabel}
                </button>
              )}
            </div>

            <div
              id={listboxId}
              aria-label="Resultados de busca"
              className="grid grid-cols-1 gap-1"
            >
              {results.map((hit, i) => (
                <SearchResult
                  key={`${hit.kind}:${hit.id}`}
                  id={`search-result-${i}`}
                  hit={hit}
                  query={query}
                  active={i === activeIndex}
                  onSetActive={() => setActiveIndex(i)}
                  onActivate={activate}
                />
              ))}
            </div>

            {fetched < total && (
              <div className="mt-5 flex justify-center">
                <button
                  type="button"
                  disabled={loadingMore}
                  onClick={() => void loadMore()}
                  className="min-h-11 rounded-xl border border-violet-400/25 bg-violet-500/10 px-6 text-sm font-black text-violet-200 transition hover:bg-violet-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/40 disabled:opacity-50"
                >
                  {loadingMore ? 'Carregando…' : 'Carregar mais'}
                </button>
              </div>
            )}
          </>
        )}

        {query.trim() && (addonHits.length > 0 || (addonLoading && !loading)) && (
          <section id={ADDON_SECTION_ID} aria-label="Resultados dos seus addons" className={results.length > 0 ? 'mt-7' : ''}>
            <h3 className="mb-3 flex items-center gap-2 text-xs font-black uppercase tracking-wider text-ink-200">
              <Puzzle size={14} className="text-violet-300" aria-hidden="true" />
              Dos seus addons
              {addonHits.length > 0 && <span className="font-mono font-normal normal-case tracking-normal text-ink-500">{addonHits.length}</span>}
            </h3>
            {addonHits.length === 0
              ? <p className="py-2 text-sm text-ink-500">Perguntando aos addons…</p>
              : (
                <div className="grid grid-cols-1 gap-1">
                  {addonHits.map((hit, i) => (
                    <SearchResult
                      key={`${hit.kind}:${hit.id}`}
                      id={`search-result-${results.length + i}`}
                      hit={hit}
                      query={query}
                      active={results.length + i === activeIndex}
                      onSetActive={() => setActiveIndex(results.length + i)}
                      onActivate={activate}
                    />
                  ))}
                </div>
              )}
          </section>
        )}

        {query.trim() && missesHere.length > 0 && (
          <div className="mt-3"><AddonNotice text={missText(missesHere)} onRetry={retryAddons} /></div>
        )}

        {!query.trim() && (
          <div className="text-center py-16 text-ink-500">
            <Search size={36} className="mx-auto mb-3 opacity-40" aria-hidden="true" />
            <div className="text-sm">Digite para buscar em {scopeInfo.label}</div>
            <div className="touch-hide mt-1 text-xs text-ink-500">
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
  hit: Hit
  query: string
  active: boolean
  onSetActive?: () => void
  onActivate: (hit: Hit, mode?: 'inline' | 'mpv') => void
}

function vodSubtitle(item: { year?: number | null; genre: string; country: string }): string {
  return [item.year ? String(item.year) : '', item.genre, countryName(item.country) ?? ''].filter(Boolean).join(' · ')
}

function SearchResult({ id, hit, query, active, onSetActive, onActivate }: ResultProps) {
  const { isFavorite, toggleFavorite, mpvAvailable } = useAppContext()
  const live = hit.kind === 'live' ? hit.group : null
  const addon = hit.kind === 'addon' ? hit : null
  // Capa que não carrega (addon fora do ar, endereço velho) vira a inicial.
  const [posterFailed, setPosterFailed] = useState(false)
  const fav = live ? isFavorite(live) : false
  // Série e título de addon abrem a ficha no Cinema; o resto toca direto.
  const playable = hit.kind === 'live' || hit.kind === 'movie'
  const verb = playable ? 'Reproduzir' : 'Abrir'
  // Capa de addon em http sai pelo proxy de imagens do servidor (ADD-17),
  // num caminho da própria origem; as do catálogo só valem em https.
  const poster = hit.kind === 'movie'
    ? tmdbImage(hit.item.meta?.poster_path, 'w92') || hit.item.logo
    : hit.kind === 'series'
      ? tmdbImage(hit.series.meta?.poster_path, 'w92') || hit.series.logo
      : hit.kind === 'addon' ? listImage(hit.item.poster) : ''
  const showPoster = addon ? poster !== '' : poster.startsWith('https://')
  const subtitle = hit.kind === 'live'
    ? hit.group.group
    : hit.kind === 'movie'
      ? vodSubtitle(hit.item)
      : hit.kind === 'addon'
        ? [ADDON_TYPE_LABEL[hit.item.type] ?? hit.item.type, hit.item.release_info, hit.item.genres[0] ?? ''].filter(Boolean).join(' · ')
        : [vodSubtitle(hit.series), `${hit.series.season_count} temp.`, `${hit.series.episode_count} ep.`].filter(Boolean).join(' · ')
  const country = live ? live.country ?? live.primary.catalog?.country : undefined
  const spokenTitle = [hit.title, countryName(country)].filter(Boolean).join(', ')

  const highlight = (text: string) => {
    if (!query.trim()) return text
    const escaped = query.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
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
      aria-current={active || undefined}
      aria-label={addon ? `${verb} ${hit.title}, do addon ${addon.addonName}` : `${verb} ${spokenTitle}`}
      className={`flex min-h-16 items-center gap-3 rounded-xl px-3 py-3 cursor-pointer sm:gap-4
        transition-all duration-150 group border focus:outline-none focus:ring-2 focus:ring-violet-500/35
        ${active
          ? 'border-violet-400/25 bg-violet-400/10'
          : 'border-transparent hover:border-violet-600/10 hover:bg-bg-elevated'
      }`}
      onClick={() => onActivate(hit)}
      onMouseEnter={onSetActive}
      onFocus={onSetActive}
      onKeyDown={(event) => {
        if (event.currentTarget !== event.target) return
        if (event.key === 'Enter') {
          event.preventDefault()
          const wantsMpv = (event.ctrlKey || event.metaKey)
          onActivate(hit, wantsMpv && mpvAvailable && playable ? 'mpv' : 'inline')
        }
        if (event.key === ' ') {
          event.preventDefault()
          onActivate(hit, 'inline')
        }
      }}
    >
      {live ? (
        <div className="w-12 h-12 rounded-lg overflow-hidden border border-violet-600/15 flex-shrink-0">
          <ChannelLogo channel={live.primary} className="w-full h-full" />
        </div>
      ) : (
        <div className="flex h-16 w-11 flex-shrink-0 items-center justify-center overflow-hidden rounded-md border border-violet-600/15 bg-bg-elevated text-lg font-black text-white/20">
          {/* Logo em http puro é barrado pela CSP do Hub; fica a inicial. */}
          {showPoster && !posterFailed
            ? <img src={poster} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={() => setPosterFailed(true)} className="h-full w-full object-cover" />
            : hit.title.slice(0, 1)}
        </div>
      )}

      {/* Info */}
      <div className="flex-1 min-w-0">
        {/* Filme e série quebram em duas linhas: numa só, "... [Card
            Preliminar]" e "... [Card Principal]" ficavam iguais na tela. */}
        <div
          title={hit.title}
          className={`font-medium text-ink-100 text-sm group-hover:text-white transition-colors ${live ? 'truncate' : 'line-clamp-2 leading-snug'}`}
        >
          {highlight(hit.title)}
        </div>
        {(subtitle || addon) && (
          <div className="text-xs text-ink-500 truncate">
            {/* Em tela estreita o selo do addon espremia o título: lá o nome
                do addon abre esta linha. */}
            {addon && <span className="font-bold text-violet-200 sm:hidden">{addon.addonName}{subtitle ? ' · ' : ''}</span>}
            {live ? highlight(subtitle) : subtitle}
          </div>
        )}
      </div>

      {/* Badges */}
      {live && (
        <div className="flex items-center gap-1.5 flex-shrink-0">
          <QualityBadge quality={live.quality} />
          <CountryBadge country={country} />
          {live.variant_count > 1 && (
            <span className="hidden rounded-md border border-violet-400/25 bg-violet-500/15 px-1.5 py-0.5 font-mono text-[10px] text-violet-200 sm:inline" title={`${live.variant_count} fontes`}>
              {live.variant_count} fontes
            </span>
          )}
        </div>
      )}
      {hit.kind === 'movie' && hit.item.quality && (
        <span className="quality-badge flex-shrink-0 border-white/20 bg-black/35 text-ink-200">{hit.item.quality}</span>
      )}
      {/* De qual addon o título veio; a fileira que o achou fica na dica. */}
      {addon && (
        <span className="hidden max-w-[40%] flex-shrink-0 truncate rounded-md border border-violet-400/25 bg-violet-500/15 px-2 py-1 text-[11px] font-bold text-violet-100 sm:inline-block" title={`${addon.addonName} · ${addon.rowName}`}>
          {addon.addonName}
        </span>
      )}

      {/* Actions */}
      {live ? (
        <div className="touch-visible-actions flex gap-1.5 opacity-100 transition-opacity sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100">
          <button
            type="button"
            onClick={e => { e.stopPropagation(); toggleFavorite(live) }}
            title={fav ? 'Remover favorito' : 'Favoritar'}
            aria-label={fav ? `Remover ${hit.title} dos favoritos` : `Adicionar ${hit.title} aos favoritos`}
            aria-pressed={fav ? 'true' : 'false'}
            className={`flex h-11 w-11 items-center justify-center rounded-md border text-sm transition-all focus:outline-none focus:ring-2 focus:ring-red-500/30
              ${fav ? 'text-red-400 border-red-500/40 bg-red-500/15' : 'text-ink-500 border-ink-700 bg-bg-elevated hover:text-red-400'}`}
          >
            <Heart size={16} fill={fav ? 'currentColor' : 'none'} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={e => { e.stopPropagation(); onActivate(hit, 'inline') }}
            aria-label={`Reproduzir ${hit.title} no player interno`}
            // No toque a linha inteira já toca; o botão só tira espaço do título.
            className="touch-hide flex h-11 w-11 items-center justify-center rounded-md bg-violet-600/80 text-sm text-white transition-colors hover:bg-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-500/35"
          >
            <Play size={15} fill="currentColor" aria-hidden="true" />
          </button>
          {mpvAvailable && (
            <button
              type="button"
              onClick={e => { e.stopPropagation(); onActivate(hit, 'mpv') }}
              title="Abrir no mpv"
              aria-label={`Abrir ${hit.title} no mpv`}
              className="touch-hide flex h-11 w-11 items-center justify-center rounded-md border border-ink-700 bg-bg-elevated text-sm text-ink-400 transition-colors hover:text-emerald-400 focus:outline-none focus:ring-2 focus:ring-emerald-500/30"
            >
              <ExternalLink size={15} aria-hidden="true" />
            </button>
          )}
        </div>
      ) : (
        <span className="flex h-11 w-8 flex-shrink-0 items-center justify-center text-ink-500" aria-hidden="true">
          {playable ? <Play size={15} fill="currentColor" /> : <ChevronRight size={18} />}
        </span>
      )}
    </div>
  )
}
