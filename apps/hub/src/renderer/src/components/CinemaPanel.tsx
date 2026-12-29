import { SaveButton } from './LibraryPages'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Clapperboard, Film, History, Layers3, Play, Search, Star, Tv2, X } from 'lucide-react'
import { fetchVodEpisodes, fetchVodMovies, fetchVodRecordings, fetchVodSeries, fetchVodSummary } from '@/api/client'
import type { Channel, ChannelVariant, SubtitleTrack, VodItem, VodMeta, VodSeries, VodSummary } from '@/types'
import { countryName } from '@/lib/country'
import { friendlySourceName } from '@/lib/display'
import { formatDuration, formatPlaybackClock } from '@/lib/format'
import { useAppContext } from '@/context/AppContext'
import type { VodProgress } from '@/lib/library'
import FilterDropdown from './FilterDropdown'
import AddonShelf from './AddonShelf'
import AddonSources from './AddonSources'
import CinemaSections from './CinemaSections'
import { NextEpisodesRow, WatchlistRow } from './WatchRows'
import type { AddonCatalogRow } from '@/api/client'
import { loadSectionCovers, mergeSections } from '@/lib/cinemaSections'
import type { AddonSection } from '@/lib/cinemaSections'
import { deferEffect } from '@/lib/deferEffect'
import { asChannel, AUDIO_TEXT, episodeLabel, episodeRef, tmdbImage, vodPlayback } from '@/lib/vod'
import type { VodPlayback } from '@/lib/vod'
import { peekSeries, SERIES_INTENT_EVENT, takeSeries } from '@/lib/cinemaIntent'
import { useBackToClose } from '@/hooks/useBackToClose'

interface Props {
  kids?: boolean
  /** `variants`: as outras fontes do título (streams de addon), para o player trocar e cair na próxima. */
  onPlay: (channel: Channel, variants?: ChannelVariant[]) => void
  /** Título de "continuar assistindo": a URL dele pode ter morrido, quem abre busca as fontes atuais. */
  onResume?: (channel: Channel) => void
}

type Tab = 'movies' | 'series' | 'recordings'

const SORT_OPTIONS = [{ value: 'title', label: 'A–Z' }]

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

const POSTER_SIZES = '(min-width: 1500px) 16vw, (min-width: 1024px) 20vw, (min-width: 768px) 25vw, (min-width: 640px) 33vw, 50vw'

function rating(meta?: VodMeta | null): number | null {
  if (meta?.imdb_rating) return meta.imdb_rating
  return meta?.vote && meta.vote_count >= 20 ? meta.vote : null
}

function runtimeLabel(minutes?: number | null): string {
  if (!minutes) return ''
  return minutes >= 60 ? `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}min` : `${minutes}min`
}

const AUDIO_LABEL: Record<string, string> = { legendado: 'LEG', dublado: 'DUB', dual: 'DUAL' }

export default function CinemaPanel({ onPlay, onResume = onPlay, kids }: Props) {
  const [summary, setSummary] = useState<VodSummary>(EMPTY_SUMMARY)
  const [summaryLoading, setSummaryLoading] = useState(true)
  const [summaryError, setSummaryError] = useState('')
  const [summaryRetry, setSummaryRetry] = useState(0)
  // Série escolhida na busca geral: o Cinema abre já na ficha dela.
  const [tab, setTab] = useState<Tab>(() => (peekSeries() ? 'series' : 'movies'))
  const [movieSources, setMovieSources] = useState<VodItem[]>([])
  const movies = useMemo(() => withoutRepeatedTitles([], movieSources), [movieSources])
  // Itens já pedidos ao servidor nesta lista (base da paginação).
  const fetchedRef = useRef(0)
  const [fetched, setFetched] = useState(0)
  const [recordings, setRecordings] = useState<VodItem[]>([])
  const [series, setSeries] = useState<VodSeries[]>([])
  const [selectedSeries, setSelectedSeries] = useState<VodSeries | null>(() => peekSeries())
  useEffect(() => {
    takeSeries()
    const open = () => {
      const wanted = takeSeries()
      if (!wanted) return
      setTab('series')
      setSelectedSeries(wanted)
    }
    window.addEventListener(SERIES_INTENT_EVENT, open)
    return () => window.removeEventListener(SERIES_INTENT_EVENT, open)
  }, [])
  const [selectedMovie, setSelectedMovie] = useState<VodItem | null>(null)
  // ADD-23: seções do Cinema. As dos addons chegam com as fileiras; as do
  // catálogo próprio, com o resumo. A seção escolhida filtra os dois.
  const [addonRows, setAddonRows] = useState<AddonCatalogRow[]>([])
  const [addonSections, setAddonSections] = useState<AddonSection[]>([])
  const [chosenSection, setChosenSection] = useState(kids ? 'desenho' : '')
  const [previews, setPreviews] = useState<Record<string, (VodSeries | VodItem)[]>>({})
  const [covers, setCovers] = useState<Record<string, string[]>>({})
  const sections = useMemo(() => mergeSections(addonSections, summary.sections), [addonSections, summary.sections])
  // Seção que sumiu (addon removido, catálogo novo) volta para "Tudo".
  const sectionInfo = sections.find(item => item.id === chosenSection) ?? null
  const section = sectionInfo?.id ?? (kids && chosenSection ? 'desenho' : '')
  const onCatalogs = useCallback((rows: AddonCatalogRow[], found: AddonSection[]) => {
    setAddonRows(rows)
    setAddonSections(found)
  }, [])
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [country, setCountry] = useState('')
  const [genre, setGenre] = useState('')
  // Quem ordena é o servidor. A escolha só aparece se ele tem a ordem padrão:
  // o servidor antigo só sabe A–Z.
  const [sort, setSort] = useState<'' | 'title'>('')
  const [sortable, setSortable] = useState(false)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState('')
  const listRequestRef = useRef(0)
  const { continueWatching } = useAppContext()
  const resumable = useMemo(
    () => continueWatching.filter(entry => ['movie', 'episode', 'recording'].includes(entry.channel.catalog?.kind ?? '')),
    [continueWatching],
  )
  // Abas sem títulos somem depois que o resumo chega ("0 programas" não ajuda).
  // Numa seção, as abas contam só os títulos dela (programas não têm seção).
  const tabCounts: Record<Tab, number> = sectionInfo
    ? { movies: sectionInfo.movies, series: sectionInfo.series, recordings: 0 }
    : { movies: summary.movies, series: summary.series, recordings: summary.recordings }
  // Seção que só existe nos addons: o catálogo próprio não tem o que mostrar.
  const vodHidden = sectionInfo !== null && sectionInfo.movies + sectionInfo.series === 0
  const tabVisible = (value: Tab) => summaryLoading || tabCounts[value] > 0
  const countryOptions = useMemo(() => summary.countries.map(facet => ({
    value: facet.value,
    label: countryName(facet.value) ?? facet.value,
    count: facet.count,
  })), [summary.countries])
  // Gêneros canônicos valem para filmes e séries; programas ficam sem filtro.
  const genreOptions = useMemo(() => {
    const facets = summary.genres_by ? (tab === 'recordings' ? [] : summary.genres_by[tab]) : summary.genres
    return facets.map(facet => ({ value: facet.value, label: facet.value, count: facet.count }))
  }, [summary.genres, summary.genres_by, tab])
  const activeGenre = section || (tab === 'recordings' && summary.genres_by) ? '' : genre
  const playVod = (item: VodItem, kind: 'movie' | 'episode', extra: { first?: string; subtitles?: SubtitleTrack[]; series?: VodSeries } = {}) => {
    const [channel, variants] = vodPlayback(item, kind, extra.first, extra.series && episodeRef(extra.series, item))
    const withSubtitles = <T extends Channel>(value: T): T => (extra.subtitles ? { ...value, subtitles: extra.subtitles } : value)
    if (variants) onPlay(withSubtitles(channel), variants.map(withSubtitles))
    else onPlay(withSubtitles(channel))
  }

  // Aba vazia depois que o resumo chega: ajuste durante o render (padrão do
  // React para estado derivado de props/dados), sem efeito em cascata.
  if (!summaryLoading && tabCounts[tab] === 0) {
    const firstWithTitles = (['movies', 'series', 'recordings'] as Tab[]).find(value => tabCounts[value] > 0)
    if (firstWithTitles) setTab(firstWithTitles)
  }

  // `summaryLoading`/`summaryError` são reiniciados por quem pede nova
  // tentativa (retrySummary); o efeito só busca.
  useEffect(() => {
    const controller = new AbortController()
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
      // O deslocamento é o que o servidor já entregou, não o que está em tela:
      // títulos repetidos são recolhidos na grade.
      const offset = append ? fetchedRef.current : 0
      const options = { q: debouncedQuery, country, genre: activeGenre, section, sort: sort || undefined, limit: 60, offset }
      const response = tab === 'movies'
        ? await fetchVodMovies(options)
        : (tab === 'recordings' ? await fetchVodRecordings(options) : await fetchVodSeries(options))
      if (requestId !== listRequestRef.current) return
      if (!response.available) throw new Error('O catálogo VOD ainda não está disponível.')
      if (response.sort === 'featured') setSortable(true)
      fetchedRef.current = offset + response.items.length
      setFetched(fetchedRef.current)
      if (tab === 'series') {
        const next = response.items as VodSeries[]
        setSeries(previous => withoutRepeatedTitles(append ? previous : [], next))
      } else {
        const next = response.items as VodItem[]
        const update = (previous: VodItem[]) => withoutRepeatedTitles(append ? previous : [], next)
        if (tab === 'movies') setMovieSources(previous => append ? [...previous, ...next] : next)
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
  }, [activeGenre, country, debouncedQuery, section, sort, tab])

  useEffect(() => (vodHidden ? undefined : deferEffect(() => load(false))), [tab, debouncedQuery, country, activeGenre, section, sort, vodHidden]) // eslint-disable-line react-hooks/exhaustive-deps

  // Capas dos cartões de seção: uma busca por seção. As fileiras dos addons e
  // o resumo do catálogo chegam em momentos diferentes, e a seção pode ganhar
  // títulos depois de já ter capas só de addon: a assinatura diz o que a
  // seção tinha quando as capas foram pedidas, e a busca se repete se mudou.
  const coverRequests = useRef<Record<string, string>>({})
  const coverKey = sections.map(item => `${item.id}:${item.rows}:${item.movies}:${item.series}`).join(',')
  useEffect(() => deferEffect(() => {
    for (const item of sections) {
      const signature = `${item.rows}:${item.movies}:${item.series}`
      if (coverRequests.current[item.id] === signature) continue
      coverRequests.current[item.id] = signature
      const row = addonRows.find(candidate => candidate.section === item.id && !candidate.search_only)
      void loadSectionCovers(item, row, titles => {
        if (coverRequests.current[item.id] === signature) setPreviews(previous => ({...previous, [item.id]: titles}))
      }).then(found => {
        // Resposta de um pedido antigo não passa por cima da do mais novo.
        if (found.length > 0 && coverRequests.current[item.id] === signature) setCovers(previous => ({ ...previous, [item.id]: found }))
      })
    }
  }), [coverKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const visible = tab === 'movies' ? movies.length : (tab === 'recordings' ? recordings.length : series.length)
  const title = tab === 'movies' ? 'Filmes' : (tab === 'recordings' ? 'Programas' : 'Séries')
  // As chaves mantêm as seções e a prateleira montadas quando o resumo chega e
  // a tela troca de forma (catálogo, sem catálogo, erro): sem elas a prateleira
  // remontava e pedia as fileiras dos addons outra vez.
  const sectionBar = <CinemaSections key="sections" sections={sections} value={section} onChange={setChosenSection} covers={covers} />
  const shelf = <AddonShelf key="shelf" onPlay={onPlay} section={section} onCatalogs={onCatalogs} />
  // O próximo episódio de addon chega sem URL: quem abre pede os streams.
  const personal = <><ResumeRow entries={resumable} onPlay={onResume} /><NextEpisodesRow onPlay={(channel, variants) => (channel.url ? onPlay(channel, variants) : onResume(channel))} /><WatchlistRow /></>
  const hero = useMemo(() => {
    const list: (VodItem | VodSeries)[] = tab === 'movies' ? movies : (tab === 'recordings' ? recordings : series)
    const backdrop = list.find(item => item.meta?.backdrop_path)
    if (backdrop) return { src: tmdbImage(backdrop.meta?.backdrop_path, 'w1280'), backdrop: true }
    const logo = list.find(item => item.logo)
    return logo ? { src: logo.logo, backdrop: false } : null
  }, [movies, recordings, series, tab])

  // Sem VOD próprio, o Cinema ainda mostra o que os addons do usuário entregam.
  if (summaryError) {
    return <div className="min-h-full bg-[#08080d] pb-16 text-white">{sectionBar}{personal}{shelf}<CinemaUnavailable error={summaryError} onRetry={() => {
      setSummaryLoading(true)
      setSummaryError('')
      setSummaryRetry(value => value + 1)
    }} /></div>
  }

  if (!summaryLoading && !summary.available) {
    // Sem catálogo próprio, os títulos de addon ainda retomam de onde pararam.
    return <div className="min-h-full bg-[#08080d] pb-16 text-white">{sectionBar}{personal}{shelf}<CinemaUnavailable /></div>
  }

  return (
    <div className="min-h-full bg-[#08080d] pb-16 text-white">
      {/* Hero compacto: o catálogo aparece já na primeira dobra. */}
      <section className="max-sm:sr-only relative isolate overflow-hidden border-b border-white/10 px-[var(--page-pad)] py-4 sm:py-8">
        {hero && (
          <img src={hero.src} alt="" className={`absolute inset-0 -z-20 h-full w-full object-cover ${hero.backdrop ? 'object-top opacity-25' : 'opacity-15 blur-sm scale-105'}`} />
        )}
        <div className="absolute inset-0 -z-10 bg-[radial-gradient(circle_at_78%_10%,rgba(245,158,11,0.16),transparent_34%),linear-gradient(90deg,#08080d_12%,rgba(8,8,13,0.82)_58%,#08080d)]" />
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-end justify-between gap-4">
          <div>
            <div className="mb-2 flex items-center gap-2 text-[10px] font-black uppercase tracking-[0.24em] text-amber-300 sm:text-xs sm:tracking-[0.28em]">
              <Clapperboard size={18} /> StreamWorks Cinema
            </div>
            <h1 className="text-2xl font-black leading-none tracking-[-0.035em] sm:text-4xl">
              {sectionInfo ? sectionInfo.label : 'Filmes, séries e programas'}
            </h1>
            {sectionInfo && <p className="mt-2 text-sm text-ink-300">{sectionInfo.description}</p>}
          </div>
          <div className="hidden flex-wrap gap-2 sm:flex">
            {tabCounts.movies > 0 && <Metric icon={<Film size={15} />} value={tabCounts.movies} label="filmes" />}
            {tabCounts.series > 0 && <Metric icon={<Tv2 size={15} />} value={tabCounts.series} label="séries" />}
            {!sectionInfo && summary.episodes > 0 && <Metric icon={<Layers3 size={15} />} value={summary.episodes} label="episódios" />}
            {tabCounts.recordings > 0 && <Metric icon={<Play size={15} />} value={tabCounts.recordings} label="programas" />}
          </div>
        </div>
      </section>

      {sectionBar}

      {personal}

      {shelf}
      {!section && !debouncedQuery && !country && !genre && sections.map(info => previews[info.id]?.length ? (
        <section key={info.id} className="mx-auto max-w-[1600px] px-[var(--page-pad)] pt-4" aria-label={info.label}>
          <div className="flex items-center justify-between"><h2 className="font-semibold">{info.label}</h2>
            <button className="min-h-11 text-xs text-violet-200" onClick={() => { setChosenSection(info.id); document.querySelector('main')?.scrollTo?.(0,0) }}>Ver tudo</button>
          </div>
          <div className="flex gap-2 overflow-x-auto [scrollbar-width:none]">{previews[info.id].map(title =>
            <button key={title.id} aria-label={`Detalhes de ${title.title}`} className="aspect-[2/3] w-[29vw] shrink-0 overflow-hidden rounded-xl sm:w-36" onClick={() => 'url' in title ? setSelectedMovie(title) : setSelectedSeries(title)}>
              <PosterImage logo={title.logo} title={title.title} meta={title.meta} />
            </button>)}</div>
        </section>
      ) : null)}

      {!vodHidden && <section className="mx-auto max-w-[1600px] px-[var(--page-pad)] py-3 sm:py-7">
        <div className="mb-3 flex flex-col gap-2 sm:mb-6 sm:gap-4 sm:border-b sm:border-white/10 sm:pb-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex rounded-xl border border-white/10 bg-black/30 p-1">
              {tabVisible('movies') && <TabButton active={tab === 'movies'} onClick={() => { setTab('movies'); setSelectedSeries(null) }} icon={<Film size={16} />}>Filmes</TabButton>}
              {tabVisible('series') && <TabButton active={tab === 'series'} onClick={() => setTab('series')} icon={<Tv2 size={16} />}>Séries</TabButton>}
              {tabVisible('recordings') && <TabButton active={tab === 'recordings'} onClick={() => { setTab('recordings'); setSelectedSeries(null) }} icon={<Play size={16} />}>Programas</TabButton>}
            </div>
            <div className="hidden font-mono text-xs text-ink-400 sm:block">{compact(total)} títulos</div>
          </div>

          <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
            <label className="relative min-w-0 flex-1">
              <span className="sr-only">Buscar no Cinema</span>
              <Search size={16} className="pointer-events-none absolute left-3 top-3.5 text-ink-500" />
              <input value={query} onChange={event => setQuery(event.target.value)} placeholder={`Buscar em ${title.toLowerCase()}`} className="min-h-11 w-full rounded-xl border border-white/10 bg-black/25 pl-10 pr-10 text-sm outline-none transition placeholder:text-ink-500 focus:border-amber-400/45 focus:ring-2 focus:ring-amber-400/15" />
              {query && <button onClick={() => setQuery('')} aria-label="Limpar busca" className="absolute right-2 top-2 flex h-7 w-7 items-center justify-center text-ink-500 hover:text-white"><X size={15} /></button>}
            </label>
            {/* Mesmo dropdown dos filtros do Ao vivo (antes, <select> nativo). */}
            <div className="flex flex-wrap gap-2" role="group" aria-label="Filtros do Cinema">
              {countryOptions.length > 0 && <FilterDropdown label="País" options={countryOptions} value={country} onChange={setCountry} />}
              {/* A seção já é um conjunto de gêneros: o filtro de gênero some nela. */}
              {!section && genreOptions.length > 0 && <FilterDropdown label="Gênero" options={genreOptions} value={genre} onChange={setGenre} />}
              {sortable && <FilterDropdown label="Ordem" options={SORT_OPTIONS} value={sort} onChange={value => setSort(value === 'title' ? 'title' : '')} allLabel="Destaques" />}
            </div>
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
            <div className="grid grid-cols-3 gap-2 sm:gap-3 md:grid-cols-4 desktop:grid-cols-5 min-[1500px]:grid-cols-6">
              {tab === 'series'
                ? series.map(item => <SeriesCard key={item.id} item={item} onClick={() => setSelectedSeries(item)} />)
                : (tab === 'movies' ? movies : recordings).map(item => <PosterCard key={item.id} item={item} onClick={() => tab === 'movies' ? setSelectedMovie(item) : onPlay(asChannel(item, 'recording'))} />)}
            </div>
            {visible === 0 && <div className="py-20 text-center text-sm text-ink-500">Nenhum título encontrado com estes filtros.</div>}
            {fetched < total && (
              <div className="mt-9 flex justify-center">
                <button disabled={loadingMore} onClick={() => void load(true)} className="min-h-11 rounded-xl border border-amber-300/25 bg-amber-300/10 px-6 text-sm font-black text-amber-200 transition hover:bg-amber-300/20 disabled:opacity-50">
                  {loadingMore ? 'Carregando…' : 'Carregar mais'}
                </button>
              </div>
            )}
          </>
        )}
      </section>}

      <p className="mx-auto max-w-[1600px] px-[var(--page-pad)] text-[11px] leading-relaxed text-ink-500">
        Capas, sinopses e fichas técnicas: <a href="https://www.themoviedb.org" target="_blank" rel="noreferrer" className="text-ink-500 underline-offset-2 hover:underline">TMDB</a>. Este produto usa a API do TMDB, mas não é endossado nem certificado pelo TMDB.
      </p>

      {selectedMovie && <TitleDrawer alternatives={movieSources.filter(v => v.url !== selectedMovie.url && titleKey(v) === titleKey(selectedMovie))} item={selectedMovie} onClose={() => setSelectedMovie(null)} onPlay={(subtitles, first) => { setSelectedMovie(null); playVod(selectedMovie, 'movie', { subtitles, first }) }} onPlayChannel={(channel, variants) => { setSelectedMovie(null); onPlay(channel, variants) }} />}
      {selectedSeries && <SeriesDrawer key={selectedSeries.id} series={selectedSeries} onClose={() => setSelectedSeries(null)} onPlay={(item, series) => { setSelectedSeries(null); playVod(item, 'episode', { series }) }} />}
    </div>
  )
}

/**
 * Continuar assistindo: cartão deitado com a capa, quanto falta e a barra de
 * progresso. O X tira o título da lista sem precisar assisti-lo até o fim.
 * Entrega o título salvo: quem abre o player busca as fontes atuais.
 */
export function ResumeRow({ entries, onPlay, all }: { all?: boolean; entries: VodProgress[]; onPlay: (...playback: VodPlayback) => void }) {
  const { saveVodProgress } = useAppContext()
  if (entries.length === 0) return null
  return (
    <section className="mx-auto max-w-[1600px] px-[var(--page-pad)] pt-6" aria-label="Continuar assistindo">
      <h2 className="mb-3 flex items-center gap-2 text-base font-black text-white sm:text-lg">
        <span className="flex h-8 w-8 items-center justify-center rounded-xl border border-amber-200/15 bg-amber-100/[0.06] text-amber-200"><History size={16} aria-hidden="true" /></span>
        Continuar assistindo
        <span className="font-mono text-xs font-normal text-ink-500">{entries.length}</span>
      </h2>
      <div className="-m-1.5 flex snap-x gap-3 overflow-x-auto p-1.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {entries.slice(0, all ? entries.length : 12).map(entry => (
          <ResumePoster
            key={entry.channel.id}
            entry={entry}
            onPlay={() => onPlay(entry.channel)}
            // Posição zero cai na regra "ainda não começou" e apaga o registro.
            onRemove={() => saveVodProgress(entry.channel, 0, entry.duration)}
          />
        ))}
      </div>
    </section>
  )
}

function ResumePoster({ entry, onPlay, onRemove }: { entry: VodProgress; onPlay: () => void; onRemove: () => void }) {
  const percent = Math.min(100, Math.round((entry.position / entry.duration) * 100))
  const left = formatDuration(Math.max(0, entry.duration - entry.position))
  return (
    <div className="group relative w-[min(19rem,82vw)] flex-shrink-0 snap-start overflow-hidden rounded-2xl border border-white/[0.08] bg-[#101018] transition hover:border-amber-300/40 focus-within:border-amber-300/50">
      <button
        type="button"
        onClick={onPlay}
        aria-label={`Continuar ${entry.channel.title}`}
        className="flex w-full items-stretch gap-3 p-2.5 pr-12 text-left focus:outline-none"
      >
        <span className="relative block aspect-[2/3] w-16 flex-shrink-0 overflow-hidden rounded-lg sm:w-20">
          <PosterImage logo={entry.channel.logo} title={entry.channel.title} sizes="80px" />
          <span className="absolute inset-0 flex items-center justify-center bg-black/35">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-amber-300 text-black"><Play size={14} fill="currentColor" className="ml-0.5" aria-hidden="true" /></span>
          </span>
        </span>
        <span className="flex min-w-0 flex-1 flex-col justify-center">
          <span className="line-clamp-2 text-sm font-black leading-tight text-white">{entry.channel.title}</span>
          <span className="mt-1 text-xs text-amber-200/90">Faltam {left}</span>
          <span className="mt-0.5 text-[11px] text-ink-500">Parou em {formatPlaybackClock(entry.position)}</span>
          <span className="mt-2 block h-1 overflow-hidden rounded-full bg-white/10" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} aria-label={`${percent}% assistido`}>
            <span className="block h-full rounded-full bg-amber-300" style={{ width: `${percent}%` }} />
          </span>
        </span>
      </button>
      <button
        type="button"
        onClick={onRemove}
        aria-label={`Tirar ${entry.channel.title} de continuar assistindo`}
        title="Tirar da lista"
        className="absolute right-0 top-0 flex h-11 w-11 items-center justify-center text-ink-500 transition hover:text-white focus:outline-none focus-visible:text-white"
      >
        <X size={15} aria-hidden="true" />
      </button>
    </div>
  )
}

function Metric({ icon, value, label }: { icon: React.ReactNode; value: number; label: string }) {
  return <div className="flex items-center gap-2 rounded-full border border-amber-200/15 bg-amber-100/[0.06] px-3 py-1.5 text-xs text-amber-100">{icon}<strong>{compact(value)}</strong><span className="text-amber-100/55">{label}</span></div>
}

function TabButton({ active, onClick, icon, children }: { active: boolean; onClick: () => void; icon: React.ReactNode; children: React.ReactNode }) {
  return <button onClick={onClick} className={`flex min-h-11 items-center gap-1.5 rounded-lg px-2 sm:px-4 text-sm font-semibold transition ${active ? 'bg-amber-300 text-black' : 'text-ink-500 hover:text-white'}`}>{icon}{children}</button>
}

function titleKey(item: { title: string; year?: number | null; meta?: VodMeta | null }) {
  if (item.meta?.imdb_id && /^tt\d+$/.test(item.meta.imdb_id)) return 'imdb:' + item.meta.imdb_id
  if (item.meta?.tmdb_id) return 'tmdb:' + item.meta.tmdb_id
  return `${(item.meta?.title || item.title).toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')}|${item.year ?? item.meta?.year ?? ''}`
}

/**
 * O mesmo título chega de várias fontes ("#Comvocê: Volume 2" cinco vezes, lado
 * a lado). Na grade fica o primeiro de cada título e ano; as outras fontes
 * continuam no servidor, só deixam de repetir a capa. Mesma regra do app Android.
 */
export function withoutRepeatedTitles<T extends { title: string; year?: number | null; meta?: VodMeta | null }>(existing: T[], page: T[]): T[] {
  const key = titleKey
  const seen = new Set(existing.map(key))
  const fresh = page.filter(item => {
    const itemKey = key(item)
    if (seen.has(itemKey)) return false
    seen.add(itemKey)
    return true
  })
  return [...existing, ...fresh]
}

function PosterImage({ logo, title, meta, sizes = POSTER_SIZES }: { logo: string; title: string; meta?: VodMeta | null; sizes?: string }) {
  const poster = meta?.poster_path ?? ''
  // Logo em http puro é barrado pela CSP do Hub (img-src só aceita https):
  // tentar carregá-lo só gerava erro no console antes de cair na inicial.
  const sources = [poster && tmdbImage(poster, 'w500'), logo.startsWith('https://') ? logo : ''].filter(Boolean)
  const [index, setIndex] = useState(0)
  const src = sources[index]
  if (!src) return <div className="flex h-full items-center justify-center bg-[radial-gradient(circle_at_top,#292536,#0a0a10_68%)] p-2 text-center text-xs font-semibold text-white/90 break-words">{title}</div>
  const hd = poster && index === 0
  return <img src={src} srcSet={hd ? `${tmdbImage(poster, 'w342')} 342w, ${tmdbImage(poster, 'w500')} 500w, ${tmdbImage(poster, 'w780')} 780w` : undefined} sizes={hd ? sizes : undefined} alt="" loading="lazy" decoding="async" onError={() => setIndex(value => value + 1)} className="h-full w-full object-cover" />
}

function PosterBadges({ item }: { item: VodItem | VodSeries }) {
  const score = rating(item.meta)
  const audio = item.audio ? AUDIO_LABEL[item.audio] : ''
  return (
    <>
      {score && <span className="absolute left-2 top-2 flex items-center gap-1 rounded-md bg-black/70 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-200"><Star size={10} fill="currentColor" />{score.toFixed(1)}</span>}
      {audio && <span className="absolute bottom-3 right-2 rounded-md border border-white/15 bg-black/70 px-1.5 py-0.5 font-mono text-[10px] text-white/80">{audio}</span>}
    </>
  )
}

function PosterCard({ item, onClick }: { item: VodItem; onClick: () => void }) {
  const title = item.meta?.title || item.title
  return (
    <button onClick={onClick} aria-label={item.title} className="group overflow-hidden rounded-xl border border-white/[0.08] bg-[#101018] text-left transition hover:-translate-y-1 hover:border-amber-300/40 hover:shadow-[0_18px_50px_rgba(0,0,0,.45)] focus:outline-none focus:ring-2 focus:ring-amber-300/50">
      <div className="relative aspect-[2/3] overflow-hidden"><PosterImage logo={item.logo} title={title} meta={item.meta} /><div className="max-sm:hidden absolute inset-0 bg-gradient-to-t from-black via-transparent to-transparent" /><span className="absolute bottom-3 left-3 flex h-11 w-11 items-center justify-center rounded-full bg-amber-300 text-black opacity-0 shadow-xl transition group-hover:opacity-100"><Play size={18} fill="currentColor" /></span>{item.quality && <span className="absolute right-2 top-2 rounded-md bg-black/70 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">{item.quality}</span>}<PosterBadges item={item} /></div>
      <div className="max-sm:sr-only sm:p-3"><h3 className="line-clamp-2 min-h-8 text-xs font-black leading-tight sm:min-h-10 sm:text-sm">{title}</h3><div className="mt-2 flex items-center gap-1.5 text-[11px] text-ink-500"><span>{item.meta?.year ?? item.year ?? '—'}</span><span>·</span><span className="truncate">{item.genres?.[0] || item.meta?.genres[0] || item.genre || 'Filme'}</span></div></div>
    </button>
  )
}

function SeriesCard({ item, onClick }: { item: VodSeries; onClick: () => void }) {
  const title = item.meta?.title || item.title
  return (
    <button onClick={onClick} aria-label={item.title} className="group overflow-hidden rounded-xl border border-white/[0.08] bg-[#101018] text-left transition hover:-translate-y-1 hover:border-violet-300/40 focus:outline-none focus:ring-2 focus:ring-violet-300/50">
      <div className="relative aspect-[2/3] overflow-hidden"><PosterImage logo={item.logo} title={title} meta={item.meta} /><div className="max-sm:hidden absolute inset-0 bg-gradient-to-t from-black via-transparent to-transparent" /><span className="max-sm:hidden absolute bottom-3 left-3 rounded-full border border-white/15 bg-black/70 px-3 py-1.5 text-xs font-black text-white">Ver episódios</span><PosterBadges item={item} /></div>
      <div className="max-sm:sr-only sm:p-3"><h3 className="line-clamp-2 min-h-8 text-xs font-black leading-tight sm:min-h-10 sm:text-sm">{title}</h3><div className="mt-2 truncate text-[11px] text-ink-500">{item.meta?.seasons ?? item.season_count} temp. · {item.episode_count} ep.{item.genres?.[0] || item.meta?.genres[0] ? ` · ${item.genres?.[0] || item.meta?.genres[0]}` : ''}</div></div>
    </button>
  )
}

const CERTIFICATION_STYLE: Record<string, string> = {
  L: 'bg-green-600 text-white',
  '10': 'bg-sky-500 text-white',
  '12': 'bg-yellow-400 text-black',
  '14': 'bg-orange-500 text-white',
  '16': 'bg-red-600 text-white',
  '18': 'bg-black text-white ring-1 ring-white/30',
}

function MetaDetails({ meta, genres = meta?.genres, audio, accent }: { meta?: VodMeta | null; genres?: string[]; audio?: string; accent: 'amber' | 'violet' }) {
  if (!meta && !audio) return null
  const facts = [meta?.year, runtimeLabel(meta?.runtime), meta?.seasons ? `${meta.seasons} temporadas` : '', meta?.network].filter(Boolean)
  const scores = [
    meta?.imdb_rating ? ['IMDb', meta.imdb_rating.toFixed(1)] : null,
    meta?.rt ? ['Rotten Tomatoes', meta.rt] : null,
    meta?.metascore ? ['Metacritic', String(meta.metascore)] : null,
    meta?.vote && meta.vote_count ? ['TMDB', meta.vote.toFixed(1)] : null,
  ].filter((value): value is string[] => value !== null)
  const chip = accent === 'amber' ? 'border-amber-200/15 bg-amber-100/[0.06] text-amber-100' : 'border-violet-300/20 bg-violet-500/10 text-violet-100'
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-400">
        {meta?.certification && <span title="Classificação indicativa" className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-black ${CERTIFICATION_STYLE[meta.certification] ?? 'border border-white/20 text-white'}`}>{meta.certification}</span>}
        {facts.map((fact, index) => <span key={String(fact)}>{index > 0 && <span className="mr-2 text-ink-500">·</span>}{fact}</span>)}
        {audio && AUDIO_TEXT[audio] && <span className="rounded-md border border-white/15 px-1.5 py-0.5 text-[11px] font-bold text-white/80">{AUDIO_TEXT[audio]}</span>}
      </div>
      {!!genres?.length && <div className="flex flex-wrap gap-2">{genres.map(genre => <span key={genre} className={`rounded-full border px-3 py-1 text-xs ${chip}`}>{genre}</span>)}</div>}
      {scores.length > 0 && <div className="flex flex-wrap gap-2">{scores.map(([label, value]) => <div key={label} className="rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2"><div className="text-[10px] font-black uppercase tracking-[0.18em] text-ink-500">{label}</div><div className="mt-0.5 flex items-center gap-1 text-lg font-black text-white">{label === 'IMDb' && <Star size={14} className="text-amber-300" fill="currentColor" />}{value}</div></div>)}</div>}
      {meta?.overview && <p className="text-sm leading-relaxed text-ink-300">{meta.overview}</p>}
      {!!meta?.directors.length && <div className="text-xs text-ink-500"><span className="font-black uppercase tracking-[0.18em] text-ink-500">{meta.seasons ? 'Criação' : 'Direção'}</span> <span className="ml-2 text-ink-300">{meta.directors.join(', ')}</span></div>}
      {!!meta?.cast.length && (
        <div>
          <div className="mb-3 text-[10px] font-black uppercase tracking-[0.18em] text-ink-500">Elenco</div>
          <div className="flex gap-3 overflow-x-auto pb-2">{meta.cast.map(person => <div key={`${person.name}-${person.character}`} className="w-20 flex-shrink-0 text-center"><div className="mx-auto h-16 w-16 overflow-hidden rounded-full bg-white/[0.06]">{person.profile_path ? <img src={tmdbImage(person.profile_path, 'w185')} alt="" loading="lazy" className="h-full w-full object-cover" /> : <div className="flex h-full items-center justify-center text-lg font-black text-white/20">{person.name.slice(0, 1)}</div>}</div><div className="mt-2 line-clamp-2 text-[11px] font-bold leading-tight text-ink-300">{person.name}</div>{person.character && <div className="mt-0.5 line-clamp-1 text-[10px] text-ink-500">{person.character}</div>}</div>)}</div>
        </div>
      )}
    </div>
  )
}

function useDrawer(onClose: () => void) {
  const dialogRef = useRef<HTMLElement>(null)
  useBackToClose(true, onClose)
  useEffect(() => {
    dialogRef.current?.focus()
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])
  return dialogRef
}

function Backdrop({ meta }: { meta?: VodMeta | null }) {
  if (!meta?.backdrop_path) return null
  return <div className="relative aspect-video max-h-72 w-full overflow-hidden"><img src={tmdbImage(meta.backdrop_path, 'w1280')} alt="" className="h-full w-full object-cover" /><div className="absolute inset-0 bg-gradient-to-t from-[#0b0b12] via-[#0b0b12]/30 to-transparent" /></div>
}

function TitleDrawer({ item, alternatives, onClose, onPlay, onPlayChannel }: { item: VodItem; alternatives: VodItem[]; onClose: () => void; onPlay: (subtitles?: SubtitleTrack[], first?: string) => void; onPlayChannel: (channel: Channel, variants?: ChannelVariant[]) => void }) {
  const dialogRef = useDrawer(onClose)
  const meta = item.meta
  const title = meta?.title || item.title
  // Legendas que os addons do usuário têm para este título (pelo id do IMDb).
  const [subtitles, setSubtitles] = useState<SubtitleTrack[]>([])
  const tracks = subtitles.length ? subtitles : undefined
  const others = item.sources?.slice(1) ?? []
  return (
    <div className="pt-safe pb-safe pr-safe fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm" onMouseDown={event => { if (event.currentTarget === event.target) onClose() }}>
      <aside ref={dialogRef} role="dialog" aria-modal="true" aria-label={`Detalhes de ${title}`} tabIndex={-1} className="relative h-full w-full max-w-2xl overflow-y-auto border-l border-white/10 bg-[#0b0b12] shadow-2xl">
        <button onClick={onClose} aria-label="Fechar filme" className="absolute right-5 top-5 z-10 flex h-11 w-11 items-center justify-center rounded-xl border border-white/10 bg-black/50 text-ink-400 backdrop-blur hover:text-white"><X /></button>
        <Backdrop meta={meta} />
        <div className={`relative flex items-end gap-5 px-5 ${meta?.backdrop_path ? '-mt-24' : 'pt-5'}`}><div className="aspect-[2/3] w-28 flex-shrink-0 overflow-hidden rounded-lg shadow-[0_18px_50px_rgba(0,0,0,.6)] sm:w-36"><PosterImage logo={item.logo} title={title} meta={meta} sizes="144px" /></div><div className="min-w-0 flex-1 pb-1 pr-12"><div className="text-[10px] font-black uppercase tracking-[0.22em] text-amber-300">Filme</div><h2 className="mt-1 text-2xl font-black leading-tight sm:text-3xl">{title}</h2>{meta?.original_title && meta.original_title !== title && <div className="mt-1 text-xs text-ink-500">{meta.original_title}</div>}</div></div>
        <div className="space-y-6 p-5">
          <SaveButton entry={{kind:"movie", item}} />
          <button onClick={() => onPlay(tracks)} className="flex min-h-12 items-center gap-2 rounded-xl bg-amber-300 px-6 text-sm font-black text-black transition hover:bg-amber-200"><Play size={18} fill="currentColor" />Assistir{item.quality && <span className="ml-1 rounded bg-black/15 px-1.5 py-0.5 font-mono text-[10px]">{item.quality}</span>}</button>
          {subtitles.length > 0 && <p className="-mt-3 text-[11px] text-ink-500">{subtitles.length === 1 ? '1 legenda dos seus addons' : `${subtitles.length} legendas dos seus addons`} no player.</p>}
          {others.length > 0 && <details>
            <summary className="cursor-pointer py-3 text-sm">Escolher a fonte ({others.length + 1})</summary>
            <p className="pb-2 text-xs text-ink-500">Se uma fonte falhar, o player passa para a próxima.</p>
            {[item.sources![0], ...others].map((source, index) => <button key={source.id} className="block min-h-11 text-left text-sm text-violet-200"
              onClick={() => onPlay(tracks, source.id)}>
              Fonte {index + 1} · {[AUDIO_TEXT[source.audio ?? ''], source.quality].filter(Boolean).join(' · ') || friendlySourceName(source.source)}
            </button>)}
          </details>}
          {others.length === 0 && alternatives.length > 0 && <details>
            <summary className="cursor-pointer py-3">Outras opções do catálogo ({alternatives.length})</summary>
            {alternatives.map((other, index) => <button key={other.id} className="block min-h-11 text-violet-200"
              onClick={() => onPlayChannel({ ...asChannel(other, 'movie'), subtitles })}>
              Opção {index + 2} · {[other.quality, other.audio, other.language].filter(Boolean).join(' · ') || other.title}
            </button>)}
          </details>}
          <MetaDetails meta={meta} genres={item.genres} audio={item.audio} accent="amber" />
          {!meta && <p className="text-sm text-ink-500">{[item.year, item.genre].filter(Boolean).join(' · ') || 'Sem ficha técnica para este título.'}</p>}
          {meta?.imdb_id && (
            <AddonSources
              quiet
              heading="Mais fontes"
              excludeUrl={item.url}
              type="movie"
              id={meta.imdb_id}
              alt={meta.tmdb_id ? [`tmdb:${meta.tmdb_id}`] : []}
              title={{ id: meta.imdb_id, name: title, poster: tmdbImage(meta.poster_path, 'w342') || item.logo, genre: item.genre, kind: 'movie' }}
              onPlay={onPlayChannel}
              onSubtitles={setSubtitles}
            />
          )}
        </div>
      </aside>
    </div>
  )
}

function SeriesDrawer({ series: opened, onClose, onPlay }: { series: VodSeries; onClose: () => void; onPlay: (item: VodItem, series: VodSeries) => void }) {
  const [season, setSeason] = useState<number | undefined>()
  const [seasons, setSeasons] = useState<{ season: number; episode_count: number }[]>([])
  const [items, setItems] = useState<VodItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [current, setCurrent] = useState<VodSeries | null>(null)
  const requestRef = useRef(0)
  const dialogRef = useDrawer(onClose)
  // A série salva na biblioteca guarda a capa do dia em que foi salva. A ficha
  // que vem com os episódios é a atual e completa a que abriu a página.
  const series = { ...opened, meta: current?.meta ?? opened.meta, logo: current?.logo || opened.logo }
  const title = series.meta?.title || series.title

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
      setCurrent(response.series)
      setSeason(response.season)
    } catch (err) {
      if (requestId === requestRef.current) setError(err instanceof Error ? err.message : String(err))
    } finally {
      if (requestId === requestRef.current) setLoading(false)
    }
  }, [series.id])

  useEffect(() => {
    const cancel = deferEffect(loadSeason)
    return () => {
      cancel()
      requestRef.current += 1
    }
  }, [loadSeason])

  return (
    <div className="pt-safe pb-safe pr-safe fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm" onMouseDown={event => { if (event.currentTarget === event.target) onClose() }}>
      <aside ref={dialogRef} role="dialog" aria-modal="true" aria-label={`Episódios de ${series.title}`} tabIndex={-1} className="h-full w-full max-w-2xl overflow-y-auto border-l border-white/10 bg-[#0b0b12] shadow-2xl">
        <header className="sticky top-0 z-10 flex items-start gap-4 border-b border-white/10 bg-[#0b0b12]/95 p-5 backdrop-blur-xl"><div className="h-24 w-16 flex-shrink-0 overflow-hidden rounded-lg"><PosterImage key={`${series.meta?.poster_path}|${series.logo}`} logo={series.logo} title={title} meta={series.meta} sizes="64px" /></div><div className="min-w-0 flex-1"><div className="text-[10px] font-black uppercase tracking-[0.22em] text-violet-300">Série</div><h2 className="mt-1 text-2xl font-black leading-tight">{title}</h2><div className="mt-2 text-xs text-ink-500">{series.season_count} temporadas · {series.episode_count} episódios{series.meta?.status ? ` · ${series.meta.status}` : ''}</div></div><button onClick={onClose} aria-label="Fechar série" className="flex h-11 w-11 items-center justify-center rounded-xl border border-white/10 text-ink-400 hover:text-white"><X /></button></header>
        <Backdrop meta={series.meta} />
        {(series.meta || series.audio) && <div className="border-b border-white/10 p-5"><MetaDetails meta={series.meta} genres={series.genres} audio={series.audio} accent="violet" /></div>}
        <div className="p-5"><SaveButton entry={{kind:"series", item:series}}/><div className="my-5 flex gap-2 overflow-x-auto">{seasons.map(item => <button key={item.season} onClick={() => void loadSeason(item.season)} aria-pressed={season === item.season} className={`min-h-10 flex-shrink-0 rounded-lg px-4 text-xs font-black ${season === item.season ? 'bg-violet-500 text-white' : 'border border-white/10 text-ink-400'}`}>Temporada {item.season} <span className="opacity-60">({item.episode_count})</span></button>)}</div>{loading ? <div className="py-16 text-center text-sm text-ink-500">Carregando episódios…</div> : error ? <div className="py-16 text-center" role="alert"><p className="text-sm text-red-200">{error}</p><button onClick={() => void loadSeason(season)} className="mt-4 min-h-10 rounded-lg border border-red-300/20 px-4 text-xs font-black text-red-100">Tentar novamente</button></div> : items.length === 0 ? <div className="py-16 text-center text-sm text-ink-500">Nenhum episódio encontrado nesta temporada.</div> : <div className="space-y-2">{items.map(item => { const label = episodeLabel(item); const number = `Episódio ${item.episode ?? '—'}`; return <button key={item.id} onClick={() => onPlay({ ...item, season: item.season ?? season }, series)} className="group flex min-h-16 w-full items-center gap-4 rounded-xl border border-white/[0.07] bg-white/[0.025] p-3 text-left transition hover:border-violet-400/35 hover:bg-violet-500/10"><span className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-violet-500/15 text-violet-300 group-hover:bg-violet-500 group-hover:text-white"><Play size={14} fill="currentColor" /></span><span className="min-w-0 flex-1"><strong className="line-clamp-1 text-sm">{label}</strong><span className="mt-1 block text-[11px] text-ink-500">{[label !== number && number, item.quality].filter(Boolean).join(' · ')}</span></span></button> })}</div>}</div>
      </aside>
    </div>
  )
}

function PosterSkeleton() {
  return <div className="grid grid-cols-3 gap-2 sm:gap-3 md:grid-cols-4 desktop:grid-cols-5 min-[1500px]:grid-cols-6">{Array.from({ length: 12 }, (_, index) => <div key={index} className="skeleton aspect-[2/3] rounded-xl" />)}</div>
}

function CinemaUnavailable({ error, onRetry }: { error?: string; onRetry?: () => void }) {
  return <div className="flex min-h-[60vh] items-center justify-center px-6 py-10"><div className="max-w-md text-center"><Clapperboard size={54} className="mx-auto mb-5 text-amber-300/45" /><h1 className="text-2xl font-black text-white">{error ? 'Cinema indisponível' : 'Cinema ainda vazio'}</h1><p className="mt-3 text-sm leading-relaxed text-ink-500">{error ? `Não foi possível consultar o catálogo: ${error}` : 'Nenhum filme ou série foi publicado neste servidor. Em Operações, na aba Pipeline, rode Update e depois Filmes e séries.'}</p>{onRetry ? <button onClick={onRetry} className="mt-5 min-h-11 rounded-xl border border-amber-300/25 bg-amber-300/10 px-5 text-sm font-black text-amber-200 transition hover:bg-amber-300/20">Tentar novamente</button> : <a href="#/operations/pipeline" className="mt-5 inline-flex min-h-11 items-center rounded-xl border border-amber-300/25 bg-amber-300/10 px-5 text-sm font-black text-amber-200 transition hover:bg-amber-300/20">Abrir o Pipeline</a>}</div></div>
}
