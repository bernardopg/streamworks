import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Clapperboard, Film, Layers3, Play, Search, Tv2, X } from 'lucide-react'
import { fetchVodEpisodes, fetchVodMovies, fetchVodRecordings, fetchVodSeries, fetchVodSummary } from '@/api/client'
import type { Channel, VodItem, VodSeries, VodSummary } from '@/types'
import { countryFlag, countryName } from '@/lib/country'

interface Props {
  onPlay: (channel: Channel) => void
}

type Tab = 'movies' | 'series' | 'recordings'

const EMPTY_SUMMARY: VodSummary = {
  ok: true,
  available: false,
  movies: 0,
  series: 0,
  recordings: 0,
  episodes: 0,
  countries: [],
  genres: [],
}

function compact(value: number): string {
  return new Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
}

function asChannel(item: VodItem, kind: 'movie' | 'episode' | 'recording'): Channel {
  const quality = ['SD', 'HD', 'FHD', '4K'].includes(item.quality ?? '')
    ? item.quality as Channel['quality']
    : 'HD'
  return {
    id: item.id,
    title: item.title,
    url: item.url,
    logo: item.logo,
    group: item.genre || 'Cinema',
    group_raw: item.genre,
    genre: item.genre,
    source: item.source,
    quality,
    tvg_id: item.id,
    catalog: {
      country: item.country,
      language: item.language,
      kind,
      genre: item.genre,
      quality,
      validation_status: 'ok',
    },
  }
}

export default function CinemaPanel({ onPlay }: Props) {
  const [summary, setSummary] = useState<VodSummary>(EMPTY_SUMMARY)
  const [summaryLoading, setSummaryLoading] = useState(true)
  const [summaryError, setSummaryError] = useState('')
  const [summaryRetry, setSummaryRetry] = useState(0)
  const [tab, setTab] = useState<Tab>('movies')
  const [movies, setMovies] = useState<VodItem[]>([])
  const [recordings, setRecordings] = useState<VodItem[]>([])
  const [series, setSeries] = useState<VodSeries[]>([])
  const [selectedSeries, setSelectedSeries] = useState<VodSeries | null>(null)
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [country, setCountry] = useState('')
  const [genre, setGenre] = useState('')
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState('')
  const listRequestRef = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    setSummaryLoading(true)
    setSummaryError('')
    fetchVodSummary(controller.signal)
      .then(setSummary)
      .catch(err => {
        if (!controller.signal.aborted) setSummaryError(err instanceof Error ? err.message : String(err))
      })
      .finally(() => { if (!controller.signal.aborted) setSummaryLoading(false) })
    return () => controller.abort()
  }, [summaryRetry])

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 220)
    return () => window.clearTimeout(timer)
  }, [query])

  const load = useCallback(async (append = false) => {
    const requestId = ++listRequestRef.current
    if (append) setLoadingMore(true)
    else setLoading(true)
    setError('')
    try {
      const currentLength = tab === 'movies'
        ? movies.length
        : (tab === 'recordings' ? recordings.length : series.length)
      const offset = append ? currentLength : 0
      const options = { q: debouncedQuery, country, genre, limit: 60, offset }
      const response = tab === 'movies'
        ? await fetchVodMovies(options)
        : (tab === 'recordings' ? await fetchVodRecordings(options) : await fetchVodSeries(options))
      if (requestId !== listRequestRef.current) return
      if (!response.available) throw new Error('O catálogo VOD ainda não está disponível.')
      if (tab === 'series') {
        const next = response.items as VodSeries[]
        setSeries(previous => append ? [...previous, ...next] : next)
      } else {
        const next = response.items as VodItem[]
        const update = (previous: VodItem[]) => append ? [...previous, ...next] : next
        if (tab === 'movies') setMovies(update)
        else setRecordings(update)
      }
      setTotal(response.total)
    } catch (err) {
      if (requestId === listRequestRef.current) setError(err instanceof Error ? err.message : String(err))
    } finally {
      if (requestId === listRequestRef.current) {
        setLoading(false)
        setLoadingMore(false)
      }
    }
  }, [country, debouncedQuery, genre, movies.length, recordings.length, series.length, tab])

  useEffect(() => { void load(false) }, [tab, debouncedQuery, country, genre]) // eslint-disable-line react-hooks/exhaustive-deps

  const visible = tab === 'movies' ? movies.length : (tab === 'recordings' ? recordings.length : series.length)
  const title = tab === 'movies' ? 'Filmes' : (tab === 'recordings' ? 'Programas' : 'Séries')
  const hero = useMemo(
    () => tab === 'movies'
      ? movies.find(item => item.logo)
      : (tab === 'recordings' ? recordings.find(item => item.logo) : series.find(item => item.logo)),
    [movies, recordings, series, tab],
  )

  if (summaryError) {
    return <CinemaUnavailable error={summaryError} onRetry={() => setSummaryRetry(value => value + 1)} />
  }

  if (!summaryLoading && !summary.available) {
    return <CinemaUnavailable />
  }

  return (
    <div className="min-h-full bg-[#08080d] pb-16 text-white">
      <section className="relative isolate min-h-[280px] overflow-hidden border-b border-white/10 px-[var(--page-pad)] py-10 sm:min-h-[340px] sm:py-14">
        {hero?.logo && (
          <img src={hero.logo} alt="" className="absolute inset-0 -z-20 h-full w-full object-cover opacity-20 blur-sm scale-105" />
        )}
        <div className="absolute inset-0 -z-10 bg-[radial-gradient(circle_at_78%_10%,rgba(245,158,11,0.18),transparent_34%),linear-gradient(90deg,#08080d_12%,rgba(8,8,13,0.80)_58%,#08080d)]" />
        <div className="mx-auto flex max-w-[1600px] flex-col justify-end">
          <div className="mb-4 flex items-center gap-2 text-xs font-black uppercase tracking-[0.28em] text-amber-300">
            <Clapperboard size={18} /> StreamWorks Cinema
          </div>
          <h1 className="max-w-3xl text-4xl font-black leading-[0.95] tracking-[-0.045em] sm:text-6xl">
            Histórias para assistir<br /><span className="text-amber-300">no seu tempo.</span>
          </h1>
          <p className="mt-5 max-w-xl text-sm leading-relaxed text-ink-400 sm:text-base">
            Filmes, séries e programas gravados vivem em um catálogo próprio, sem interferir nos canais ao vivo.
          </p>
          <div className="mt-7 flex flex-wrap gap-2">
            <Metric icon={<Film size={15} />} value={summary.movies} label="filmes" />
            <Metric icon={<Tv2 size={15} />} value={summary.series} label="séries" />
            <Metric icon={<Layers3 size={15} />} value={summary.episodes} label="episódios" />
            <Metric icon={<Play size={15} />} value={summary.recordings} label="programas" />
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-[1600px] px-[var(--page-pad)] py-7">
        <div className="mb-6 flex flex-col gap-4 border-b border-white/10 pb-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex rounded-xl border border-white/10 bg-black/30 p-1">
              <TabButton active={tab === 'movies'} onClick={() => { setTab('movies'); setSelectedSeries(null) }} icon={<Film size={16} />}>Filmes</TabButton>
              <TabButton active={tab === 'series'} onClick={() => setTab('series')} icon={<Tv2 size={16} />}>Séries</TabButton>
              <TabButton active={tab === 'recordings'} onClick={() => { setTab('recordings'); setSelectedSeries(null) }} icon={<Play size={16} />}>Programas</TabButton>
            </div>
            <div className="font-mono text-xs text-ink-600">{compact(total)} títulos</div>
          </div>

          <div className="grid gap-3 sm:grid-cols-[minmax(240px,1fr)_180px_220px]">
            <label className="relative">
              <span className="sr-only">Buscar no Cinema</span>
              <Search size={16} className="pointer-events-none absolute left-3 top-3.5 text-ink-600" />
              <input value={query} onChange={event => setQuery(event.target.value)} placeholder={`Buscar em ${title.toLowerCase()}`} className="min-h-11 w-full rounded-xl border border-white/10 bg-black/25 pl-10 pr-10 text-sm outline-none transition placeholder:text-ink-700 focus:border-amber-400/45 focus:ring-2 focus:ring-amber-400/15" />
              {query && <button onClick={() => setQuery('')} aria-label="Limpar busca" className="absolute right-2 top-2 flex h-7 w-7 items-center justify-center text-ink-500 hover:text-white"><X size={15} /></button>}
            </label>
            <select value={country} onChange={event => setCountry(event.target.value)} className="min-h-11 rounded-xl border border-white/10 bg-[#101018] px-3 text-sm text-ink-300 outline-none focus:border-amber-400/45">
              <option value="">Todos os países</option>
              {summary.countries.map(facet => <option key={facet.value} value={facet.value}>{countryFlag(facet.value)} {countryName(facet.value) ?? facet.value} · {compact(facet.count)}</option>)}
            </select>
            <select value={genre} onChange={event => setGenre(event.target.value)} className="min-h-11 rounded-xl border border-white/10 bg-[#101018] px-3 text-sm text-ink-300 outline-none focus:border-amber-400/45">
              <option value="">Todos os gêneros</option>
              {summary.genres.map(facet => <option key={facet.value} value={facet.value}>{facet.value} · {compact(facet.count)}</option>)}
            </select>
          </div>
        </div>

        {error && (
          <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-400/20 bg-red-500/10 px-4 py-3 text-sm text-red-200" role="alert">
            <span>{error}</span>
            <button onClick={() => void load(false)} className="rounded-lg border border-red-200/20 px-3 py-1.5 text-xs font-black transition hover:bg-red-100/10">Tentar novamente</button>
          </div>
        )}

        {loading ? <PosterSkeleton /> : (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 desktop:grid-cols-5 min-[1500px]:grid-cols-6">
              {tab === 'series'
                ? series.map(item => <SeriesCard key={item.id} item={item} onClick={() => setSelectedSeries(item)} />)
                : (tab === 'movies' ? movies : recordings).map(item => <PosterCard key={item.id} item={item} onClick={() => onPlay(asChannel(item, tab === 'movies' ? 'movie' : 'recording'))} />)}
            </div>
            {visible === 0 && <div className="py-20 text-center text-sm text-ink-500">Nenhum título encontrado com estes filtros.</div>}
            {visible < total && (
              <div className="mt-9 flex justify-center">
                <button disabled={loadingMore} onClick={() => void load(true)} className="min-h-11 rounded-xl border border-amber-300/25 bg-amber-300/10 px-6 text-sm font-black text-amber-200 transition hover:bg-amber-300/20 disabled:opacity-50">
                  {loadingMore ? 'Carregando…' : 'Carregar mais'}
                </button>
              </div>
            )}
          </>
        )}
      </section>

      {selectedSeries && <SeriesDrawer series={selectedSeries} onClose={() => setSelectedSeries(null)} onPlay={item => { setSelectedSeries(null); onPlay(asChannel(item, 'episode')) }} />}
    </div>
  )
}

function Metric({ icon, value, label }: { icon: React.ReactNode; value: number; label: string }) {
  return <div className="flex items-center gap-2 rounded-full border border-amber-200/15 bg-amber-100/[0.06] px-3 py-1.5 text-xs text-amber-100">{icon}<strong>{compact(value)}</strong><span className="text-amber-100/55">{label}</span></div>
}

function TabButton({ active, onClick, icon, children }: { active: boolean; onClick: () => void; icon: React.ReactNode; children: React.ReactNode }) {
  return <button onClick={onClick} className={`flex min-h-10 items-center gap-2 rounded-lg px-4 text-sm font-black transition ${active ? 'bg-amber-300 text-black' : 'text-ink-500 hover:text-white'}`}>{icon}{children}</button>
}

function PosterImage({ logo, title }: { logo: string; title: string }) {
  const [failed, setFailed] = useState(false)
  if (!logo || failed) return <div className="flex h-full items-center justify-center bg-[radial-gradient(circle_at_top,#292536,#0a0a10_68%)] text-4xl font-black text-white/15">{title.slice(0, 1)}</div>
  return <img src={logo} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover" />
}

function PosterCard({ item, onClick }: { item: VodItem; onClick: () => void }) {
  return (
    <button onClick={onClick} className="group overflow-hidden rounded-xl border border-white/[0.08] bg-[#101018] text-left transition hover:-translate-y-1 hover:border-amber-300/40 hover:shadow-[0_18px_50px_rgba(0,0,0,.45)] focus:outline-none focus:ring-2 focus:ring-amber-300/50">
      <div className="relative aspect-[2/3] overflow-hidden"><PosterImage logo={item.logo} title={item.title} /><div className="absolute inset-0 bg-gradient-to-t from-black via-transparent to-transparent" /><span className="absolute bottom-3 left-3 flex h-11 w-11 items-center justify-center rounded-full bg-amber-300 text-black opacity-0 shadow-xl transition group-hover:opacity-100"><Play size={18} fill="currentColor" /></span>{item.quality && <span className="absolute right-2 top-2 rounded-md bg-black/70 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">{item.quality}</span>}</div>
      <div className="p-3"><h3 className="line-clamp-2 min-h-10 text-sm font-black leading-tight">{item.title}</h3><div className="mt-2 flex items-center gap-1.5 text-[11px] text-ink-600"><span>{item.year ?? '—'}</span><span>·</span><span className="truncate">{item.genre || 'Filme'}</span></div></div>
    </button>
  )
}

function SeriesCard({ item, onClick }: { item: VodSeries; onClick: () => void }) {
  return (
    <button onClick={onClick} className="group overflow-hidden rounded-xl border border-white/[0.08] bg-[#101018] text-left transition hover:-translate-y-1 hover:border-violet-300/40 focus:outline-none focus:ring-2 focus:ring-violet-300/50">
      <div className="relative aspect-[2/3] overflow-hidden"><PosterImage logo={item.logo} title={item.title} /><div className="absolute inset-0 bg-gradient-to-t from-black via-transparent to-transparent" /><span className="absolute bottom-3 left-3 rounded-full border border-white/15 bg-black/70 px-3 py-1.5 text-xs font-black text-white">Ver episódios</span></div>
      <div className="p-3"><h3 className="line-clamp-2 min-h-10 text-sm font-black leading-tight">{item.title}</h3><div className="mt-2 text-[11px] text-ink-600">{item.season_count} temp. · {item.episode_count} ep.</div></div>
    </button>
  )
}

function SeriesDrawer({ series, onClose, onPlay }: { series: VodSeries; onClose: () => void; onPlay: (item: VodItem) => void }) {
  const [season, setSeason] = useState<number | undefined>()
  const [seasons, setSeasons] = useState<{ season: number; episode_count: number }[]>([])
  const [items, setItems] = useState<VodItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const requestRef = useRef(0)
  const dialogRef = useRef<HTMLElement>(null)

  const loadSeason = useCallback(async (selectedSeason?: number) => {
    const requestId = ++requestRef.current
    setSeason(selectedSeason)
    setLoading(true)
    setError('')
    try {
      const response = await fetchVodEpisodes(series.id, selectedSeason)
      if (requestId !== requestRef.current) return
      if (!response.available) throw new Error('Os episódios desta série ainda não estão disponíveis.')
      setSeasons(response.seasons)
      setItems(response.items)
      setSeason(response.season)
    } catch (err) {
      if (requestId === requestRef.current) setError(err instanceof Error ? err.message : String(err))
    } finally {
      if (requestId === requestRef.current) setLoading(false)
    }
  }, [series.id])

  useEffect(() => {
    void loadSeason()
    dialogRef.current?.focus()
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => {
      requestRef.current += 1
      window.removeEventListener('keydown', onKeyDown)
    }
  }, [loadSeason, onClose])

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm" onMouseDown={event => { if (event.currentTarget === event.target) onClose() }}>
      <aside ref={dialogRef} role="dialog" aria-modal="true" aria-label={`Episódios de ${series.title}`} tabIndex={-1} className="h-full w-full max-w-2xl overflow-y-auto border-l border-white/10 bg-[#0b0b12] shadow-2xl">
        <header className="sticky top-0 z-10 flex items-start gap-4 border-b border-white/10 bg-[#0b0b12]/95 p-5 backdrop-blur-xl"><div className="h-24 w-16 flex-shrink-0 overflow-hidden rounded-lg"><PosterImage logo={series.logo} title={series.title} /></div><div className="min-w-0 flex-1"><div className="text-[10px] font-black uppercase tracking-[0.22em] text-violet-300">Série</div><h2 className="mt-1 text-2xl font-black leading-tight">{series.title}</h2><div className="mt-2 text-xs text-ink-500">{series.season_count} temporadas · {series.episode_count} episódios</div></div><button onClick={onClose} aria-label="Fechar série" className="flex h-11 w-11 items-center justify-center rounded-xl border border-white/10 text-ink-400 hover:text-white"><X /></button></header>
        <div className="p-5"><div className="mb-5 flex gap-2 overflow-x-auto">{seasons.map(item => <button key={item.season} onClick={() => void loadSeason(item.season)} aria-pressed={season === item.season} className={`min-h-10 flex-shrink-0 rounded-lg px-4 text-xs font-black ${season === item.season ? 'bg-violet-500 text-white' : 'border border-white/10 text-ink-400'}`}>Temporada {item.season} <span className="opacity-60">({item.episode_count})</span></button>)}</div>{loading ? <div className="py-16 text-center text-sm text-ink-500">Carregando episódios…</div> : error ? <div className="py-16 text-center" role="alert"><p className="text-sm text-red-200">{error}</p><button onClick={() => void loadSeason(season)} className="mt-4 min-h-10 rounded-lg border border-red-300/20 px-4 text-xs font-black text-red-100">Tentar novamente</button></div> : items.length === 0 ? <div className="py-16 text-center text-sm text-ink-500">Nenhum episódio encontrado nesta temporada.</div> : <div className="space-y-2">{items.map(item => <button key={item.id} onClick={() => onPlay(item)} className="group flex min-h-16 w-full items-center gap-4 rounded-xl border border-white/[0.07] bg-white/[0.025] p-3 text-left transition hover:border-violet-400/35 hover:bg-violet-500/10"><span className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-violet-500/15 text-violet-300 group-hover:bg-violet-500 group-hover:text-white"><Play size={14} fill="currentColor" /></span><span className="min-w-0 flex-1"><strong className="line-clamp-1 text-sm">{item.title}</strong><span className="mt-1 block text-[11px] text-ink-600">Episódio {item.episode ?? '—'} {item.quality ? `· ${item.quality}` : ''}</span></span></button>)}</div>}</div>
      </aside>
    </div>
  )
}

function PosterSkeleton() {
  return <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 desktop:grid-cols-5 min-[1500px]:grid-cols-6">{Array.from({ length: 12 }, (_, index) => <div key={index} className="skeleton aspect-[2/3] rounded-xl" />)}</div>
}

function CinemaUnavailable({ error, onRetry }: { error?: string; onRetry?: () => void }) {
  return <div className="flex min-h-full items-center justify-center px-6"><div className="max-w-md text-center"><Clapperboard size={54} className="mx-auto mb-5 text-amber-300/45" /><h1 className="text-2xl font-black text-white">{error ? 'Cinema indisponível' : 'Cinema em preparação'}</h1><p className="mt-3 text-sm leading-relaxed text-ink-500">{error ? `Não foi possível consultar o catálogo: ${error}` : 'A playlist VOD ainda está sendo validada. Quando a primeira geração terminar, filmes e séries aparecerão aqui automaticamente.'}</p>{onRetry ? <button onClick={onRetry} className="mt-5 min-h-11 rounded-xl border border-amber-300/25 bg-amber-300/10 px-5 text-sm font-black text-amber-200 transition hover:bg-amber-300/20">Tentar novamente</button> : <code className="mt-5 inline-block rounded-lg border border-white/10 bg-black/30 px-3 py-2 text-xs text-amber-200">streamworks vod</code>}</div></div>
}
