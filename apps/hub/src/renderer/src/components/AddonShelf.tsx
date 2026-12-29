import { SaveButton } from './LibraryPages'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Puzzle, Search, X } from 'lucide-react'
import { fetchAddonCatalog, listImage, fetchAddonCatalogs, fetchAddonMeta, searchAddons } from '@/api/client'
import type { AddonCatalogRow, AddonItem, AddonMeta, AddonMiss, AddonSearchRow, AddonVideo } from '@/api/client'
import type { Channel, ChannelVariant } from '@/types'
import type { AddonSection } from '@/lib/cinemaSections'
import { deferEffect } from '@/lib/deferEffect'
import { ADDON_TITLE_INTENT_EVENT, peekAddonTitle, takeAddonTitle } from '@/lib/cinemaIntent'
import { missText, retrySearch } from '@/lib/addonMisses'
import AddonNotice from './AddonNotice'
import AddonSources from './AddonSources'
import { useBackToClose } from '@/hooks/useBackToClose'

// ADD-04/ADD-06: o que os addons do usuário entregam aparece no Cinema como
// fileiras; a ficha lista os streams por addon. Todo texto de addon é texto
// puro (o React escapa), e só `url` toca dentro do app.

interface Props {
  onPlay: (channel: Channel, variants?: ChannelVariant[]) => void
  /** ADD-23: seção do Cinema escolhida; vazio mostra as fileiras de todas. */
  section?: string
  /** Avisa quais fileiras e seções os addons têm, para o Cinema montar as seções. */
  onCatalogs?: (catalogs: AddonCatalogRow[], sections: AddonSection[]) => void
}

type Row = Pick<AddonCatalogRow, 'addon' | 'addon_name' | 'type' | 'id' | 'name'> & { paged?: boolean }

// Fileiras abertas de início; o resto fica atrás de "Mostrar mais fileiras".
// Cada fileira aberta é um pedido ao addon, e uma dúzia de addons passa de 40.
const MAX_ROWS = 12
const TYPE_LABEL: Record<string, string> = { movie: 'Filme', series: 'Série', channel: 'Canal', tv: 'TV', anime: 'Anime', dorama: 'Dorama', novela: 'Novela', novelinha: 'Novelinha', desenho: 'Desenho' }
// Addons repetem o nome da fileira entre tipos ("Popular" de filmes e de séries).
const ROW_TYPE_LABEL: Record<string, string> = { movie: 'Filmes', series: 'Séries', channel: 'Canais', tv: 'TV', anime: 'Animes', dorama: 'Doramas', novela: 'Novelas', novelinha: 'Novelinhas', desenho: 'Desenhos' }

/** "Filmes · Cinemeta"; sem o tipo quando a fileira já se chama assim. */
function rowOrigin(row: Row): string {
  const type = ROW_TYPE_LABEL[row.type] ?? row.type
  return type.toLowerCase() === row.name.trim().toLowerCase() ? row.addon_name : `${type} · ${row.addon_name}`
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

const rowKey = (row: Pick<Row, 'addon' | 'type' | 'id'>) => `${row.addon}/${row.type}/${row.id}`

export default function AddonShelf({ onPlay, section = '', onCatalogs }: Props) {
  const [catalogs, setCatalogs] = useState<AddonCatalogRow[]>([])
  // ADD-24: addons em pausa, cujas fileiras o servidor deixou de fora.
  const [paused, setPaused] = useState<AddonMiss[]>([])
  const [expanded, setExpanded] = useState(false)
  // Trocar de seção recolhe as fileiras: ajuste durante o render (padrão do
  // React para estado derivado de props), sem efeito em cascata.
  const [shownSection, setShownSection] = useState(section)
  if (shownSection !== section) {
    setShownSection(section)
    setExpanded(false)
  }
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<{ rows: AddonSearchRow[]; misses: AddonMiss[] } | null>(null)
  const [searching, setSearching] = useState(false)
  // Título escolhido na busca geral: a prateleira abre já na ficha dele.
  const [selected, setSelected] = useState<AddonItem | null>(() => peekAddonTitle())
  useEffect(() => {
    takeAddonTitle()
    const open = () => {
      const wanted = takeAddonTitle()
      if (wanted) setSelected(wanted)
    }
    window.addEventListener(ADDON_TITLE_INTENT_EVENT, open)
    return () => window.removeEventListener(ADDON_TITLE_INTENT_EVENT, open)
  }, [])

  const loadCatalogs = (signal?: AbortSignal) => fetchAddonCatalogs(signal)
    .then(res => {
      // A fileira já aberta mantém o objeto: um novo a faria pedir tudo outra vez.
      setCatalogs(previous => {
        const open = new Map(previous.map(row => [rowKey(row), row]))
        return (res.catalogs ?? []).map(row => open.get(rowKey(row)) ?? row)
      })
      setPaused(res.unanswered ?? [])
      onCatalogs?.(res.catalogs ?? [], res.sections ?? [])
    })
    .catch(() => { /* sem addons ou servidor antigo: a seção não aparece */ })

  useEffect(() => {
    const controller = new AbortController()
    void loadCatalogs(controller.signal)
    return () => controller.abort()
    // `onCatalogs` é só o aviso da resposta: uma função nova não refaz o pedido.
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const canSearch = catalogs.some(row => row.search)
  const text = query.trim()

  useEffect(() => {
    if (text.length < 2) return undefined
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setSearching(true)
      searchAddons(text, controller.signal)
        .then(res => setResults({ rows: res.rows ?? [], misses: res.unanswered ?? [] }))
        .catch(() => { if (!controller.signal.aborted) setResults({ rows: [], misses: [] }) })
        .finally(() => { if (!controller.signal.aborted) setSearching(false) })
    }, 300)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [text])

  const retryResults = async (found: NonNullable<typeof results>) => {
    const again = await retrySearch(found.misses, text)
    // Outra busca pode ter respondido nesse meio tempo: ela manda.
    setResults(current => (current === found ? { rows: [...found.rows, ...again.rows], misses: again.misses } : current))
  }

  const available = useMemo(
    () => catalogs.filter(row => !row.search_only && (!section || row.section === section)),
    [catalogs, section],
  )
  const rows = expanded ? available : available.slice(0, MAX_ROWS)
  const hidden = available.length - rows.length
  const showingSearch = text.length >= 2
  const pausedHere = paused.filter(miss => !section || miss.catalogs.some(catalog => catalog.section === section))
  const drawer = selected && <AddonTitleDrawer item={selected} onClose={() => setSelected(null)} onPlay={(channel, variants) => { setSelected(null); onPlay(channel, variants) }} />
  // Sem fileiras (ainda carregando, ou seção sem fileira de addon) a
  // prateleira some, mas a ficha pedida pela busca geral continua abrindo.
  if (catalogs.length === 0 && pausedHere.length === 0) return drawer || null
  if (section && available.length === 0 && pausedHere.length === 0 && !showingSearch) return drawer || null

  return (
    <section className="mx-auto max-w-[1600px] px-[var(--page-pad)] pt-3 sm:pt-6" aria-label="Dos seus addons">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 className="max-sm:sr-only flex items-center gap-2 text-sm font-black text-white"><Puzzle size={16} className="text-violet-300" />Dos seus addons</h2>
        {canSearch && (
          <label className="relative w-full sm:w-72">
            <span className="sr-only">Buscar nos addons</span>
            <Search size={15} className="pointer-events-none absolute left-3 top-3 text-ink-500" />
            <input value={query} onChange={event => setQuery(event.target.value)} placeholder="Buscar nos addons" className="min-h-10 w-full rounded-xl border border-white/10 bg-black/25 pl-9 pr-9 text-sm outline-none transition placeholder:text-ink-500 focus:border-violet-400/45 focus:ring-2 focus:ring-violet-400/15" />
            {query && <button onClick={() => { setQuery(''); setResults(null) }} aria-label="Limpar busca nos addons" className="absolute right-2 top-1.5 flex h-7 w-7 items-center justify-center text-ink-500 hover:text-white"><X size={14} /></button>}
          </label>
        )}
      </div>

      {showingSearch ? (
        searching && !results
          ? <RowSkeleton />
          : results && (
            <>
              {results.misses.length > 0 && <AddonNotice text={missText(results.misses)} onRetry={() => retryResults(results)} />}
              {results.rows.length === 0 && results.misses.length === 0 && <p className="py-6 text-sm text-ink-500">Nenhum addon encontrou “{text}”.</p>}
              {results.rows.map(row => <ShelfRow key={rowKey(row)} row={row} initial={row.items} onSelect={setSelected} />)}
            </>
          )
      ) : (
        <>
          {pausedHere.length > 0 && <AddonNotice text={missText(pausedHere)} onRetry={() => loadCatalogs()} />}
          {rows.map(row => <ShelfRow key={rowKey(row)} row={row} onSelect={setSelected} />)}
          {hidden > 0 && (
            <button onClick={() => setExpanded(true)} className="mb-5 min-h-11 rounded-xl border border-violet-300/25 bg-violet-400/10 px-5 text-sm font-black text-violet-100 transition hover:bg-violet-400/20">
              Mostrar mais {hidden} {hidden === 1 ? 'fileira' : 'fileiras'}
            </button>
          )}
        </>
      )}

      {drawer}
    </section>
  )
}

function RowSkeleton() {
  return <div className="flex gap-3 overflow-hidden pb-4" aria-hidden="true">{Array.from({ length: 8 }, (_, index) => <div key={index} className="aspect-[2/3] w-[29vw] flex-shrink-0 animate-pulse rounded-xl bg-white/[0.06] sm:w-36" />)}</div>
}

function ShelfRow({ row, initial, onSelect }: { row: Row; initial?: AddonItem[]; onSelect: (item: AddonItem) => void }) {
  const [grid, setGrid] = useState(false)
  const [items, setItems] = useState<AddonItem[]>(initial ?? [])
  const [loading, setLoading] = useState(!initial)
  // `skip` da página que falhou: a nova tentativa pede só ela.
  const [error, setError] = useState<{ text: string; skip: number } | null>(null)
  const [more, setMore] = useState<number | null>(null)

  const load = useCallback(async (skip: number) => {
    setLoading(true)
    setError(null)
    try {
      const res = await fetchAddonCatalog(row, { skip })
      if (!res.ok) throw new Error(res.unanswered?.length ? missText(res.unanswered) : res.error ?? 'O addon não respondeu')
      setItems(previous => {
        const all = skip ? [...previous, ...res.items] : res.items
        return Array.from(new Map(all.map(item => [JSON.stringify([item.type, item.id]), item])).values())
      })
      setMore(res.has_more && res.items.length > 0 ? res.next_skip ?? null : null)
    } catch (e) {
      setError({ text: message(e), skip })
    } finally {
      setLoading(false)
    }
  }, [row])

  useEffect(() => (initial ? undefined : deferEffect(() => load(0))), [initial, load])

  if (!loading && !error && items.length === 0) return null
  return (
    <div className="mb-5">
      <h3 className="mb-2 flex items-baseline gap-2 text-base font-semibold text-white sm:text-xs sm:font-black sm:uppercase sm:tracking-wider">
        {row.name.toLowerCase() === 'popular' ? 'Populares' : row.name.toLowerCase() === 'new' ? 'Novidades' : row.name}
        <span className="text-xs font-normal normal-case tracking-normal text-ink-400">{rowOrigin(row)}</span>
        {items.length > 0 && <button aria-expanded={grid} onClick={() => setGrid(!grid)} className="ml-auto min-h-11 shrink-0 text-xs font-medium normal-case tracking-normal text-violet-200">{grid ? 'Recolher' : 'Ver tudo'}</button>}
      </h3>
      {error && <AddonNotice text={error.text} onRetry={() => load(error.skip)} />}
      {error && items.length === 0
        ? null
        : loading && items.length === 0
          ? <RowSkeleton />
          : (
            <div className={grid ? 'grid grid-cols-3 gap-2 sm:grid-cols-5 desktop:grid-cols-6 [&>button]:w-full' : 'flex gap-2 sm:gap-3 overflow-x-auto sm:pb-3 [scrollbar-width:none]'}>
              {items.map(item => <ShelfCard key={`${item.type}/${item.id}`} item={item} onClick={() => onSelect(item.addon ? item : { ...item, addon: row.addon })} />)}
              {more !== null && (
                <button onClick={() => void load(more)} disabled={loading} className="flex aspect-[2/3] w-[29vw] flex-shrink-0 items-center justify-center rounded-xl border border-dashed border-white/15 text-xs font-black text-ink-300 transition hover:border-violet-300/50 hover:text-white disabled:opacity-50 sm:w-36">
                  {loading ? 'Carregando…' : 'Mais'}
                </button>
              )}
            </div>
          )}
    </div>
  )
}

function Poster({ item }: { item: Pick<AddonItem, 'poster' | 'name'> }) {
  const [failed, setFailed] = useState(false)
  if (!item.poster || failed) {
    return <div className="flex h-full w-full items-center justify-center bg-gradient-to-br from-violet-500/20 to-[#101018] p-3 text-center text-xs font-black leading-tight text-ink-200">{item.name}</div>
  }
  return <img src={listImage(item.poster)} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={() => setFailed(true)} className="h-full w-full object-cover" />
}

// AUD-32: a fileira do addon mistura o que toca com o que só tem ficha.
const SOURCE_LABEL = { own: 'No catálogo', none: 'Sem fonte' } as const

function ShelfCard({ item, onClick }: { item: AddonItem; onClick: () => void }) {
  const source = item.source && SOURCE_LABEL[item.source]
  return (
    <button onClick={onClick} aria-label={`Abrir ${item.name}${source ? `, ${source.toLowerCase()}` : ''}`} className="group w-[29vw] flex-shrink-0 overflow-hidden rounded-xl border border-white/[0.08] bg-[#101018] text-left transition hover:-translate-y-0.5 hover:border-violet-300/45 focus:outline-none focus:ring-2 focus:ring-violet-300/50 sm:w-36">
      <div className="relative aspect-[2/3] overflow-hidden">
        <div className={`h-full w-full ${item.source === 'none' ? 'opacity-45' : ''}`}><Poster item={item} /></div>
        {source && <span aria-hidden="true" className={`absolute bottom-1.5 left-1.5 rounded-md px-1.5 py-0.5 text-[10px] font-bold ${item.source === 'own' ? 'bg-emerald-400 text-black' : 'bg-black/80 text-ink-100'}`}>{source}</span>}
      </div>
      <div className="max-sm:sr-only sm:p-2.5">
        <div className="line-clamp-2 text-xs font-black leading-tight">{item.name}</div>
        <div className="mt-1 text-[10px] text-ink-400">{[TYPE_LABEL[item.type] ?? item.type, item.release_info].filter(Boolean).join(' · ')}</div>
      </div>
    </button>
  )
}

function AddonTitleDrawer({ item, onClose, onPlay }: { item: AddonItem; onClose: () => void; onPlay: (channel: Channel, variants?: ChannelVariant[]) => void }) {
  const dialogRef = useRef<HTMLElement>(null)
  const [meta, setMeta] = useState<AddonMeta | null>(null)
  const [video, setVideo] = useState<AddonVideo | null>(null)
  const [season, setSeason] = useState<number | null>(null)
  const [metaSettled, setMetaSettled] = useState(false)
  // Canal ao vivo; os "vídeos" de um canal são os programas que já passaram
  // (catch-up da conta Xtream), tocados pela URL de arquivo do painel.
  const isLive = item.type === 'tv' || item.type === 'channel'
  // Título de tipo de seção (`anime`, `dorama`…) é série quando a ficha traz
  // episódios e filme quando não traz: só a ficha diz, então ele espera por ela.
  const bySection = !isLive && item.type !== 'movie' && item.type !== 'series'
  const isSeries = item.type === 'series' || (bySection && (meta?.videos.length ?? 0) > 0)
  const shown = meta ?? item

  useBackToClose(true, onClose)
  useEffect(() => {
    dialogRef.current?.focus()
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); onClose() }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  useEffect(() => {
    const controller = new AbortController()
    fetchAddonMeta(item.type, item.id, controller.signal)
      .then(res => {
        if (!res.meta) return
        setMeta(res.meta)
        const seasons = res.meta.videos.map(entry => entry.season).filter((value): value is number => value != null && value > 0)
        if (seasons.length) setSeason(Math.min(...seasons))
      })
      .catch(() => { /* sem ficha: fica o que veio do catálogo */ })
      .finally(() => { if (!controller.signal.aborted) setMetaSettled(true) })
    return () => controller.abort()
  }, [item])

  const target = isSeries ? video?.id : isLive && video ? video.id : bySection && !metaSettled ? undefined : item.id
  const pastShows = isLive ? meta?.videos ?? [] : []

  const seasons = useMemo(() => {
    const found = new Set<number>()
    for (const entry of meta?.videos ?? []) if (entry.season != null) found.add(entry.season)
    return [...found].sort((a, b) => a - b)
  }, [meta])
  const episodes = useMemo(
    () => (meta?.videos ?? [])
      .filter(entry => seasons.length === 0 || entry.season === season)
      .sort((a, b) => (a.episode ?? 0) - (b.episode ?? 0)),
    [meta, season, seasons.length],
  )
  return (
    <div className="pt-safe pb-safe pr-safe fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm" onMouseDown={event => { if (event.currentTarget === event.target) onClose() }}>
      <aside ref={dialogRef} role="dialog" aria-modal="true" aria-label={`Detalhes de ${shown.name}`} tabIndex={-1} className="relative h-full w-full max-w-2xl overflow-y-auto border-l border-white/10 bg-[#0b0b12] shadow-2xl">
        <button onClick={onClose} aria-label="Fechar título" className="absolute right-5 top-5 z-10 flex h-11 w-11 items-center justify-center rounded-xl border border-white/10 bg-black/50 text-ink-400 backdrop-blur hover:text-white"><X /></button>
        {shown.background && <div className="relative aspect-video max-h-72 w-full overflow-hidden"><img src={listImage(shown.background)} alt="" referrerPolicy="no-referrer" className="h-full w-full object-cover" /><div className="absolute inset-0 bg-gradient-to-t from-[#0b0b12] via-[#0b0b12]/30 to-transparent" /></div>}
        <div className={`relative flex items-end gap-5 px-5 ${shown.background ? '-mt-24' : 'pt-5'}`}>
          <div className="aspect-[2/3] w-28 flex-shrink-0 overflow-hidden rounded-lg shadow-[0_18px_50px_rgba(0,0,0,.6)] sm:w-36"><Poster item={shown} /></div>
          <div className="min-w-0 flex-1 pb-1 pr-12">
            <div className="text-[10px] font-black uppercase tracking-[0.22em] text-violet-300">{TYPE_LABEL[item.type] ?? item.type} · addon</div>
            <h2 className="mt-1 text-2xl font-black leading-tight sm:text-3xl">{shown.name}</h2>
            <div className="mt-1 text-xs text-ink-500">{[shown.release_info, shown.runtime, shown.imdb_rating && `IMDb ${shown.imdb_rating}`, ...shown.genres.slice(0, 3)].filter(Boolean).join(' · ')}</div>
          </div>
        </div>
        <div className="space-y-6 p-5">
          <SaveButton entry={{kind:'addon', item}}/>
          {shown.description && <p className="whitespace-pre-line text-sm leading-relaxed text-ink-300">{shown.description}</p>}

          {isSeries && (
            <div>
              <h3 className="mb-2 text-base font-semibold text-white sm:text-xs sm:font-black sm:uppercase sm:tracking-wider">Episódios</h3>
              {!meta && <p className="text-sm text-ink-500">Carregando a ficha…</p>}
              {meta && meta.videos.length === 0 && <p className="text-sm text-ink-500">O addon não listou episódios desta série.</p>}
              {seasons.length > 1 && (
                <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="Temporadas">
                  {seasons.map(value => <button key={value} onClick={() => setSeason(value)} aria-pressed={season === value} className={`min-h-9 rounded-lg px-3 text-xs font-black transition ${season === value ? 'bg-violet-400 text-black' : 'border border-white/10 text-ink-300 hover:text-white'}`}>{value === 0 ? 'Especiais' : `T${value}`}</button>)}
                </div>
              )}
              <ul className="max-h-64 space-y-1 overflow-y-auto">
                {episodes.map(entry => (
                  <li key={entry.id}>
                    <button onClick={() => setVideo(entry)} aria-pressed={video?.id === entry.id} className={`flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-left text-sm transition ${video?.id === entry.id ? 'bg-violet-400/15 text-white' : 'text-ink-300 hover:bg-white/5'}`}>
                      <span className="w-8 flex-shrink-0 font-mono text-xs text-ink-500">{entry.episode ?? '–'}</span>
                      <span className="min-w-0 flex-1 truncate">{entry.title || `Episódio ${entry.episode ?? ''}`}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {pastShows.length > 0 && (
            <div>
              <h3 className="mb-2 text-base font-semibold text-white sm:text-xs sm:font-black sm:uppercase sm:tracking-wider">Programas anteriores</h3>
              <ul className="max-h-64 space-y-1 overflow-y-auto">
                <li>
                  <button onClick={() => setVideo(null)} aria-pressed={video === null} className={`flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-left text-sm transition ${video === null ? 'bg-violet-400/15 text-white' : 'text-ink-300 hover:bg-white/5'}`}>
                    <span className="w-20 flex-shrink-0 font-mono text-xs text-emerald-300">Ao vivo</span>
                    <span className="min-w-0 flex-1 truncate">Agora</span>
                  </button>
                </li>
                {pastShows.map(entry => (
                  <li key={entry.id}>
                    <button onClick={() => setVideo(entry)} aria-pressed={video?.id === entry.id} className={`flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-left text-sm transition ${video?.id === entry.id ? 'bg-violet-400/15 text-white' : 'text-ink-300 hover:bg-white/5'}`}>
                      <span className="w-20 flex-shrink-0 font-mono text-xs text-ink-500">{airedAt(entry.released)}</span>
                      <span className="min-w-0 flex-1 truncate">{entry.title}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {target && (
            <AddonSources
              key={target}
              type={item.type}
              id={target}
              heading={isLive ? (video ? 'Programa anterior' : 'Ao vivo') : undefined}
              title={{
                id: target,
                name: video && video.season != null && video.episode != null
                  ? `${shown.name} · T${video.season}E${video.episode}`
                  : video && isLive ? `${shown.name} · ${video.title}` : shown.name,
                poster: shown.poster,
                genre: shown.genres[0] ?? '',
                kind: video ? 'episode' : isLive ? 'live' : 'movie',
                ...(isLive ? {} : {
                  ref: {
                    addon_type: item.type,
                    ...(isSeries && video ? {
                      series_id: item.id, series_title: shown.name,
                      ...(video.season != null && video.episode != null ? { season: video.season, episode: video.episode } : {}),
                    } : {}),
                  },
                }),
              }}
              series={isSeries ? item.id : undefined}
              onPlay={onPlay}
            />
          )}
        </div>
      </aside>
    </div>
  )
}

/** "qua 20:00": dia e hora locais de um programa que já passou. */
export function airedAt(released: string): string {
  const date = new Date(released)
  if (Number.isNaN(date.getTime())) return ''
  const day = date.toLocaleDateString('pt-BR', { weekday: 'short' }).replace('.', '')
  const hour = date.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })
  return `${day} ${hour}`
}
