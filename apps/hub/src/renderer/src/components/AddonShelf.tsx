import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ExternalLink, Play, Puzzle, Search, X } from 'lucide-react'
import { fetchAddonCatalog, fetchAddonCatalogs, fetchAddonMeta, fetchAddonStreams, searchAddons } from '@/api/client'
import type { AddonCatalogRow, AddonItem, AddonMeta, AddonReport, AddonStream, AddonVideo } from '@/api/client'
import type { Channel } from '@/types'
import { deferEffect } from '@/lib/deferEffect'

// ADD-04/ADD-06: o que os addons do usuário entregam aparece no Cinema como
// fileiras; a ficha lista os streams por addon. Todo texto de addon é texto
// puro (o React escapa), e só `url` toca dentro do app.

interface Props {
  onPlay: (channel: Channel) => void
}

type Row = Pick<AddonCatalogRow, 'addon' | 'addon_name' | 'type' | 'id' | 'name'> & { paged?: boolean }

const MAX_ROWS = 12
const TYPE_LABEL: Record<string, string> = { movie: 'Filme', series: 'Série', channel: 'Canal', tv: 'TV' }

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function streamQuality(text: string): Channel['quality'] {
  if (/\b(2160p?|4k|uhd)\b/i.test(text)) return '4K'
  if (/\b1080p?\b|\bfhd\b/i.test(text)) return 'FHD'
  if (/\b(480p?|360p?|sd)\b/i.test(text)) return 'SD'
  return 'HD'
}

export function formatSize(bytes: number | null): string {
  if (!bytes) return ''
  const gib = bytes / 1024 ** 3
  return gib >= 1 ? `${gib.toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`
}

export function streamChannel(stream: AddonStream, item: AddonItem, video?: AddonVideo): Channel {
  const quality = streamQuality(`${stream.name} ${stream.title} ${stream.filename}`)
  const episode = video && video.season != null && video.episode != null
    ? ` · T${video.season}E${video.episode}`
    : ''
  return {
    id: `addon:${stream.addon}:${video?.id ?? item.id}`,
    title: `${item.name}${episode}`,
    url: stream.url ?? '',
    headers: Object.keys(stream.headers).length ? stream.headers : undefined,
    logo: item.poster,
    group: 'Addons',
    source: stream.addon_name,
    quality,
    tvg_id: video?.id ?? item.id,
    catalog: {
      country: '',
      language: '',
      kind: video ? 'episode' : 'movie',
      genre: item.genres[0] ?? '',
      quality,
      validation_status: 'ok',
    },
  }
}

export default function AddonShelf({ onPlay }: Props) {
  const [catalogs, setCatalogs] = useState<AddonCatalogRow[]>([])
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<(Row & { items: AddonItem[] })[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [selected, setSelected] = useState<AddonItem | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchAddonCatalogs(controller.signal)
      .then(res => setCatalogs(res.catalogs ?? []))
      .catch(() => { /* sem addons ou servidor antigo: a seção não aparece */ })
    return () => controller.abort()
  }, [])

  const canSearch = catalogs.some(row => row.search)
  const text = query.trim()

  useEffect(() => {
    if (text.length < 2) return undefined
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setSearching(true)
      searchAddons(text, controller.signal)
        .then(res => setResults(res.rows ?? []))
        .catch(() => { if (!controller.signal.aborted) setResults([]) })
        .finally(() => { if (!controller.signal.aborted) setSearching(false) })
    }, 300)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [text])

  const rows = useMemo(() => catalogs.filter(row => !row.search_only).slice(0, MAX_ROWS), [catalogs])
  if (catalogs.length === 0) return null
  const showingSearch = text.length >= 2

  return (
    <section className="mx-auto max-w-[1600px] px-[var(--page-pad)] pt-6" aria-label="Dos seus addons">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-sm font-black text-white"><Puzzle size={16} className="text-violet-300" />Dos seus addons</h2>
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
          : results && results.length === 0
            ? <p className="py-6 text-sm text-ink-500">Nenhum addon encontrou “{text}”.</p>
            : (results ?? []).map(row => <ShelfRow key={`${row.addon}/${row.type}/${row.id}`} row={row} initial={row.items} onSelect={setSelected} />)
      ) : rows.map(row => <ShelfRow key={`${row.addon}/${row.type}/${row.id}`} row={row} onSelect={setSelected} />)}

      {selected && <AddonTitleDrawer item={selected} onClose={() => setSelected(null)} onPlay={channel => { setSelected(null); onPlay(channel) }} />}
    </section>
  )
}

function RowSkeleton() {
  return <div className="flex gap-3 overflow-hidden pb-4" aria-hidden="true">{Array.from({ length: 8 }, (_, index) => <div key={index} className="aspect-[2/3] w-32 flex-shrink-0 animate-pulse rounded-xl bg-white/[0.06] sm:w-36" />)}</div>
}

function ShelfRow({ row, initial, onSelect }: { row: Row; initial?: AddonItem[]; onSelect: (item: AddonItem) => void }) {
  const [items, setItems] = useState<AddonItem[]>(initial ?? [])
  const [loading, setLoading] = useState(!initial)
  const [error, setError] = useState('')
  const [more, setMore] = useState<number | null>(null)

  const load = useCallback(async (skip: number) => {
    setLoading(true)
    setError('')
    try {
      const res = await fetchAddonCatalog(row, { skip })
      if (!res.ok) throw new Error(res.error ?? 'O addon não respondeu')
      setItems(previous => {
        const seen = new Set(previous.map(item => item.id))
        return [...(skip ? previous : []), ...res.items.filter(item => skip === 0 || !seen.has(item.id))]
      })
      setMore(res.has_more && res.items.length > 0 ? res.next_skip ?? null : null)
    } catch (e) {
      setError(message(e))
    } finally {
      setLoading(false)
    }
  }, [row])

  useEffect(() => (initial ? undefined : deferEffect(() => load(0))), [initial, load])

  if (!loading && !error && items.length === 0) return null
  return (
    <div className="mb-5">
      <h3 className="mb-2 flex items-baseline gap-2 text-xs font-black uppercase tracking-wider text-ink-200">
        {row.name}
        <span className="font-normal normal-case tracking-normal text-ink-500">{row.addon_name}</span>
      </h3>
      {error
        ? <p className="flex items-center gap-3 py-3 text-xs text-amber-200/80">{error}<button onClick={() => void load(0)} className="rounded-lg border border-white/15 px-2.5 py-1 text-[11px] font-bold text-ink-100 hover:bg-white/10">Tentar de novo</button></p>
        : loading && items.length === 0
          ? <RowSkeleton />
          : (
            <div className="flex gap-3 overflow-x-auto pb-3 [scrollbar-width:thin]">
              {items.map(item => <ShelfCard key={`${item.type}/${item.id}`} item={item} onClick={() => onSelect(item)} />)}
              {more !== null && (
                <button onClick={() => void load(more)} disabled={loading} className="flex aspect-[2/3] w-32 flex-shrink-0 items-center justify-center rounded-xl border border-dashed border-white/15 text-xs font-black text-ink-300 transition hover:border-violet-300/50 hover:text-white disabled:opacity-50 sm:w-36">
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
  return <img src={item.poster} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={() => setFailed(true)} className="h-full w-full object-cover" />
}

function ShelfCard({ item, onClick }: { item: AddonItem; onClick: () => void }) {
  return (
    <button onClick={onClick} aria-label={`Abrir ${item.name}`} className="group w-32 flex-shrink-0 overflow-hidden rounded-xl border border-white/[0.08] bg-[#101018] text-left transition hover:-translate-y-0.5 hover:border-violet-300/45 focus:outline-none focus:ring-2 focus:ring-violet-300/50 sm:w-36">
      <div className="aspect-[2/3] overflow-hidden"><Poster item={item} /></div>
      <div className="p-2.5">
        <div className="line-clamp-2 text-xs font-black leading-tight">{item.name}</div>
        <div className="mt-1 text-[10px] text-ink-400">{[TYPE_LABEL[item.type] ?? item.type, item.release_info].filter(Boolean).join(' · ')}</div>
      </div>
    </button>
  )
}

function AddonTitleDrawer({ item, onClose, onPlay }: { item: AddonItem; onClose: () => void; onPlay: (channel: Channel) => void }) {
  const dialogRef = useRef<HTMLElement>(null)
  const [meta, setMeta] = useState<AddonMeta | null>(null)
  const [video, setVideo] = useState<AddonVideo | null>(null)
  const [season, setSeason] = useState<number | null>(null)
  const [streams, setStreams] = useState<AddonStream[] | null>(null)
  const [reports, setReports] = useState<AddonReport[]>([])
  const [error, setError] = useState('')
  const isSeries = item.type === 'series'
  const shown = meta ?? item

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
    return () => controller.abort()
  }, [item])

  const target = isSeries ? video?.id : item.id
  useEffect(() => {
    if (!target) return undefined
    const controller = new AbortController()
    fetchAddonStreams(item.type, target, controller.signal)
      .then(res => { setStreams(res.streams ?? []); setReports(res.addons ?? []) })
      .catch(e => { if (!controller.signal.aborted) { setStreams([]); setError(message(e)) } })
    return () => controller.abort()
  }, [item.type, target])

  const pickVideo = (entry: AddonVideo) => {
    setStreams(null)
    setReports([])
    setError('')
    setVideo(entry)
  }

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
  const grouped = useMemo(() => {
    const groups = new Map<string, { name: string; streams: AddonStream[] }>()
    for (const stream of streams ?? []) {
      const group = groups.get(stream.addon) ?? { name: stream.addon_name, streams: [] }
      group.streams.push(stream)
      groups.set(stream.addon, group)
    }
    return [...groups.entries()]
  }, [streams])
  const failed = reports.filter(report => report.status !== 'ok')

  return (
    <div className="pt-safe pb-safe pr-safe fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm" onMouseDown={event => { if (event.currentTarget === event.target) onClose() }}>
      <aside ref={dialogRef} role="dialog" aria-modal="true" aria-label={`Detalhes de ${shown.name}`} tabIndex={-1} className="relative h-full w-full max-w-2xl overflow-y-auto border-l border-white/10 bg-[#0b0b12] shadow-2xl">
        <button onClick={onClose} aria-label="Fechar título" className="absolute right-5 top-5 z-10 flex h-11 w-11 items-center justify-center rounded-xl border border-white/10 bg-black/50 text-ink-400 backdrop-blur hover:text-white"><X /></button>
        {shown.background && <div className="relative aspect-video max-h-72 w-full overflow-hidden"><img src={shown.background} alt="" referrerPolicy="no-referrer" className="h-full w-full object-cover" /><div className="absolute inset-0 bg-gradient-to-t from-[#0b0b12] via-[#0b0b12]/30 to-transparent" /></div>}
        <div className={`relative flex items-end gap-5 px-5 ${shown.background ? '-mt-24' : 'pt-5'}`}>
          <div className="aspect-[2/3] w-28 flex-shrink-0 overflow-hidden rounded-lg shadow-[0_18px_50px_rgba(0,0,0,.6)] sm:w-36"><Poster item={shown} /></div>
          <div className="min-w-0 flex-1 pb-1 pr-12">
            <div className="text-[10px] font-black uppercase tracking-[0.22em] text-violet-300">{TYPE_LABEL[item.type] ?? item.type} · addon</div>
            <h2 className="mt-1 text-2xl font-black leading-tight sm:text-3xl">{shown.name}</h2>
            <div className="mt-1 text-xs text-ink-500">{[shown.release_info, shown.runtime, shown.imdb_rating && `IMDb ${shown.imdb_rating}`, ...shown.genres.slice(0, 3)].filter(Boolean).join(' · ')}</div>
          </div>
        </div>
        <div className="space-y-6 p-5">
          {shown.description && <p className="whitespace-pre-line text-sm leading-relaxed text-ink-300">{shown.description}</p>}

          {isSeries && (
            <div>
              <h3 className="mb-2 text-xs font-black uppercase tracking-wider text-ink-200">Episódios</h3>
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
                    <button onClick={() => pickVideo(entry)} aria-pressed={video?.id === entry.id} className={`flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-left text-sm transition ${video?.id === entry.id ? 'bg-violet-400/15 text-white' : 'text-ink-300 hover:bg-white/5'}`}>
                      <span className="w-8 flex-shrink-0 font-mono text-xs text-ink-500">{entry.episode ?? '–'}</span>
                      <span className="min-w-0 flex-1 truncate">{entry.title || `Episódio ${entry.episode ?? ''}`}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {(!isSeries || video) && (
            <div>
              <h3 className="mb-2 text-xs font-black uppercase tracking-wider text-ink-200">Streams</h3>
              {streams === null && <p className="text-sm text-ink-500">Consultando os addons…</p>}
              {error && <p role="alert" className="text-sm text-red-200">{error}</p>}
              {streams !== null && streams.length === 0 && !error && <p className="text-sm text-ink-500">Nenhum addon habilitado tem stream para este título.</p>}
              {grouped.map(([key, group]) => (
                <div key={key} className="mb-4">
                  <div className="mb-1.5 text-[11px] font-bold text-ink-500">{group.name}</div>
                  <ul className="space-y-1.5">
                    {group.streams.map((stream, index) => <StreamRow key={`${key}-${index}`} stream={stream} onPlay={() => onPlay(streamChannel(stream, shown, video ?? undefined))} />)}
                  </ul>
                </div>
              ))}
              {failed.length > 0 && <p className="text-[11px] text-amber-200/70">Sem resposta: {failed.map(report => `${report.name} (${report.message})`).join('; ')}.</p>}
            </div>
          )}
        </div>
      </aside>
    </div>
  )
}

function StreamRow({ stream, onPlay }: { stream: AddonStream; onPlay: () => void }) {
  const details = [formatSize(stream.size), stream.not_web_ready ? 'pode não tocar no navegador' : ''].filter(Boolean).join(' · ')
  const external = stream.kind === 'externalUrl'
    ? stream.external_url
    : stream.kind === 'ytId' ? `https://www.youtube.com/watch?v=${stream.yt_id}` : ''
  return (
    <li className="flex items-center gap-3 rounded-xl border border-white/[0.08] bg-white/[0.03] p-2.5">
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-bold text-ink-50">{stream.name || (stream.kind === 'infoHash' ? 'Torrent' : 'Stream')}</div>
        {stream.title && <div className="line-clamp-3 whitespace-pre-line text-xs text-ink-400">{stream.title}</div>}
        {(details || stream.reason) && <div className="mt-0.5 text-[11px] text-ink-500">{stream.reason || details}</div>}
      </div>
      {stream.playable
        ? <button onClick={onPlay} aria-label={`Assistir ${stream.name || 'stream'}`} className="flex min-h-10 flex-shrink-0 items-center gap-1.5 rounded-lg bg-violet-400 px-3 text-xs font-black text-black transition hover:bg-violet-300"><Play size={14} fill="currentColor" />Assistir</button>
        : external
          ? <a href={external} target="_blank" rel="noreferrer noopener" className="flex min-h-10 flex-shrink-0 items-center gap-1.5 rounded-lg border border-white/15 px-3 text-xs font-black text-ink-100 transition hover:bg-white/10"><ExternalLink size={14} />Abrir fora</a>
          : <span className="flex-shrink-0 rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] font-bold text-ink-500">Indisponível</span>}
    </li>
  )
}
