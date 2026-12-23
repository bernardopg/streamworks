import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Search, SearchX, X } from 'lucide-react'
import type { Category, Channel, ChannelGroup, ChannelVariant } from '@/types'
import { fetchCategoryBrands, fetchChannelGroups } from '@/api/client'
import type { CatalogFacets, CatalogFilters, CategoryBrandsResponse } from '@/api/client'
import ChannelCard from './ChannelCard'
import FilterDropdown from './FilterDropdown'
import type { FilterOption } from './FilterDropdown'
import EmptyState from './EmptyState'
import { useArrowNav } from '@/hooks/useArrowNav'
import { useAppContext } from '@/context/AppContext'
import { channelCountry, channelToGroup, serverCardCount } from '@/lib/groups'
import { countryName, preferredCountry } from '@/lib/country'

const GRID_STYLE: React.CSSProperties = {
  gridTemplateColumns: 'repeat(auto-fill, minmax(var(--card-min), 1fr))',
}

const UNKNOWN_COUNTRY = '__unknown__'
const EMPTY_COUNTRIES: { country: string; count: number }[] = []

function uniqueGroups(groups: ChannelGroup[]): ChannelGroup[] {
  const seen = new Set<string>()
  return groups.filter(group => {
    if (seen.has(group.key)) return false
    seen.add(group.key)
    return true
  })
}

function groupCountry(group: ChannelGroup): string {
  return group.country === undefined ? channelCountry(group.primary) : group.country.trim().toUpperCase()
}

function countryLabel(code: string): string {
  if (!code) return 'Sem país'
  if (code === 'LATAM') return 'América Latina'
  return countryName(code) ?? code
}

function sortGroups(groups: ChannelGroup[]): ChannelGroup[] {
  return [...groups].sort((left, right) => left.display_name.localeCompare(
    right.display_name,
    'pt-BR',
    { sensitivity: 'base', numeric: true },
  ))
}

interface Props {
  category: Category
  groups: ChannelGroup[]
  countries?: { country: string; count: number }[]
  brandFilter: string | null
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  onClearBrand: () => void
  /** Emissora escolhida no dropdown; o estado vive no App (a sidebar usa o mesmo). */
  onSelectBrand?: (brand: string) => void
  /** Lista na ordem da tela, para o zapping do player seguir o que se vê. */
  onGroupsChange?: (groups: ChannelGroup[]) => void
}

type Facet = CategoryBrandsResponse['brands'][number]

const NO_FILTERS: Required<CatalogFilters> = { genre: '', quality: '', format: '', health: '', adult: '' }

/** Opções de um filtro a partir das contagens do servidor. */
function facetOptions(facets: CatalogFacets, dimension: keyof CatalogFacets): FilterOption[] {
  return (facets[dimension] ?? []).map(item => ({ value: item.value, label: item.label, count: item.count }))
}

export default function CategoryGrid({
  category,
  groups: initialGroups,
  countries: initialCountries = EMPTY_COUNTRIES,
  brandFilter,
  onPlay,
  onClearBrand,
  onSelectBrand,
  onGroupsChange,
}: Props) {
  const { favoriteEntries } = useAppContext()
  const sentinelRef = useRef<HTMLDivElement>(null)
  const loadingMoreRef = useRef(false)
  const onArrowNav = useArrowNav('grid')
  const [groups, setGroups] = useState(() => (brandFilter ? [] : uniqueGroups(initialGroups)))
  const [countries, setCountries] = useState(initialCountries)
  // Total do servidor para a consulta filtrada; null até a primeira resposta.
  const [serverTotal, setServerTotal] = useState<number | null>(null)
  const [country, setCountry] = useState('')
  const [sport, setSport] = useState('')
  const [facets, setFacets] = useState<Facet[]>([])
  // Filtros do índice único: saúde e classificação vazias = padrão do servidor
  // (só funcionando, só livre); "Todas" pede explicitamente `all`.
  const [catalogFilters, setCatalogFilters] = useState<Required<CatalogFilters>>(NO_FILTERS)
  const [catalogFacets, setCatalogFacets] = useState<CatalogFacets>({})
  const catalogKey = JSON.stringify(catalogFilters)
  const catalogActive = catalogKey !== JSON.stringify(NO_FILTERS)
  const setCatalogFilter = useCallback((key: keyof CatalogFilters, value: string) => {
    setCatalogFilters(previous => ({ ...previous, [key]: value }))
  }, [])
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [loadingMore, setLoadingMore] = useState(Boolean(brandFilter))
  const [hasMore, setHasMore] = useState(!brandFilter && category.count > serverCardCount(initialGroups))
  const [homeCountry] = useState(preferredCountry)

  useEffect(() => {
    let cancelled = false
    fetchCategoryBrands(category.slug)
      .then(response => {
        if (cancelled || !response.ok) return
        setFacets(response.brands)
        setCatalogFacets(response.facets ?? {})
      })
      .catch(() => { if (!cancelled) setFacets([]) })
    return () => { cancelled = true }
  }, [category.slug])

  const sportLabels = useMemo(
    () => new Set(facets.filter(facet => facet.kind === 'sport').map(facet => facet.brand)),
    [facets],
  )
  // A sidebar filtra modalidade pelo mesmo parâmetro `brand`; aqui ela aparece
  // no dropdown de modalidade, não no de emissora.
  const brandIsSport = brandFilter != null && sportLabels.has(brandFilter)
  const sportValue = sport || (brandIsSport ? brandFilter : '')
  const brandValue = brandFilter && !brandIsSport ? brandFilter : ''

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 220)
    return () => window.clearTimeout(timer)
  }, [query])

  // Estado derivado de props/filtros ajustado durante o render (padrão do
  // React), e não em efeito: sem filtro a grade volta aos grupos iniciais;
  // com filtro novo ela esvazia e mostra carregando até a busca abaixo.
  const view = {
    slug: category.slug,
    count: category.count,
    initialGroups,
    initialCountries,
    brandFilter,
    sport,
    country,
    debouncedQuery,
    catalogKey,
  }
  const [previousView, setPreviousView] = useState(view)
  const viewChanged = (Object.keys(view) as (keyof typeof view)[])
    .some(key => view[key] !== previousView[key])
  if (viewChanged) {
    const filterChanged = (['slug', 'brandFilter', 'sport', 'country', 'debouncedQuery', 'catalogKey'] as const)
      .some(key => view[key] !== previousView[key])
    setPreviousView(view)
    if (!brandFilter && !sport && !country && !debouncedQuery && !catalogActive) {
      const uniqueInitialGroups = uniqueGroups(initialGroups)
      setGroups(uniqueInitialGroups)
      setCountries(initialCountries)
      setHasMore(category.count > serverCardCount(uniqueInitialGroups))
    } else if (filterChanged) {
      setGroups([])
      setHasMore(false)
      setLoadingMore(true)
    }
  }

  useEffect(() => {
    if (!brandFilter && !sport && !country && !debouncedQuery && !catalogActive) return
    let cancelled = false
    loadingMoreRef.current = true
    fetchChannelGroups({
      category: category.slug,
      brand: brandFilter ?? undefined,
      sport: sport || undefined,
      country: country || undefined,
      q: debouncedQuery || undefined,
      sort: 'country',
      limit: 60,
      ...(JSON.parse(catalogKey) as CatalogFilters),
    })
      .then(response => {
        if (cancelled || !response.ok) return
        const unique = uniqueGroups(response.groups)
        setGroups(unique)
        setCountries(response.countries ?? [])
        // Mescla: uma resposta sem alguma dimensão não apaga o filtro da tela.
        if (response.facets) {
          const next = response.facets as CatalogFacets
          setCatalogFacets(previous => ({ ...previous, ...next }))
        }
        setServerTotal(response.total)
        setHasMore(serverCardCount(unique) < response.total)
      })
      .catch(() => {
        if (!cancelled) setHasMore(false)
      })
      .finally(() => {
        if (!cancelled) {
          loadingMoreRef.current = false
          setLoadingMore(false)
        }
      })
    return () => {
      cancelled = true
      loadingMoreRef.current = false
    }
  }, [category.slug, brandFilter, sport, country, debouncedQuery, catalogActive, catalogKey])

  const loadMore = useCallback(async () => {
    if (loadingMoreRef.current || !hasMore) return
    loadingMoreRef.current = true
    setLoadingMore(true)
    try {
      const currentLength = serverCardCount(groups)
      const response = await fetchChannelGroups({
        category: category.slug,
        brand: brandFilter ?? undefined,
        sport: sport || undefined,
        country: country || undefined,
        q: debouncedQuery || undefined,
        sort: 'country',
        limit: 60,
        offset: currentLength,
        ...catalogFilters,
      })
      if (response.ok && response.groups.length > 0) {
        setGroups(previous => uniqueGroups([...previous, ...response.groups]))
        setCountries(response.countries ?? [])
        setServerTotal(response.total)
        setHasMore(currentLength + serverCardCount(response.groups) < response.total)
      } else {
        setHasMore(false)
      }
    } catch {
      setHasMore(false)
    } finally {
      loadingMoreRef.current = false
      setLoadingMore(false)
    }
  }, [brandFilter, sport, category.slug, country, debouncedQuery, groups, hasMore, catalogFilters])

  useEffect(() => {
    const element = sentinelRef.current
    if (!element || !hasMore || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(
      entries => { if (entries[0]?.isIntersecting) void loadMore() },
      { rootMargin: '600px' },
    )
    observer.observe(element)
    return () => observer.disconnect()
  }, [hasMore, loadMore])

  const countryOptions = useMemo(() => countries
    .map(entry => ({
      value: entry.country || UNKNOWN_COUNTRY,
      label: countryLabel(entry.country),
      count: entry.count,
    }))
    // O país da casa abre a lista; o resto em ordem alfabética.
    .sort((left, right) => Number(right.value === homeCountry) - Number(left.value === homeCountry)
      || left.label.localeCompare(right.label, 'pt-BR', { sensitivity: 'base' })), [countries, homeCountry])
  const sportOptions = useMemo(() => facets
    .filter(facet => facet.kind === 'sport')
    .map(facet => ({ value: facet.brand, label: facet.brand, count: facet.count })), [facets])
  const brandOptions = useMemo(() => facets
    .filter(facet => facet.kind !== 'sport')
    .map(facet => ({ value: facet.brand, label: facet.brand, count: facet.count })), [facets])

  const selectSport = useCallback((next: string) => {
    setSport(next)
    if (brandIsSport) onClearBrand()
  }, [brandIsSport, onClearBrand])
  const selectBrand = useCallback((next: string) => {
    if (!next) onClearBrand()
    else onSelectBrand?.(next)
  }, [onClearBrand, onSelectBrand])

  const favoriteGroups = useMemo(() => {
    const byKey = new Map<string, ChannelGroup>()
    for (const group of groups) {
      byKey.set(group.key, group)
      for (const variant of group.variants) byKey.set(variant.id, group)
    }

    const selected = favoriteEntries
      .filter(entry => {
        const channel = entry.channel
        const loaded = byKey.has(entry.key)
        const belongsToCategory = loaded || channel.categories?.includes(category.slug)
        if (!belongsToCategory) return false
        const code = (byKey.get(entry.key)?.country ?? channelCountry(channel)).toUpperCase()
        if (country && (country === UNKNOWN_COUNTRY ? code !== '' : code !== country)) return false
        // Favorito não carrega modalidade: só entra se o servidor o devolveu.
        if (sportValue && !loaded) return false
        if (brandValue && !channel.title.toLocaleUpperCase('pt-BR').includes(brandValue.toLocaleUpperCase('pt-BR'))) return false
        if (debouncedQuery && !channel.title.toLocaleLowerCase('pt-BR').includes(debouncedQuery.toLocaleLowerCase('pt-BR'))) return false
        return true
      })
      .map(entry => byKey.get(entry.key) ?? { ...channelToGroup(entry.channel), key: entry.key })

    return sortGroups(uniqueGroups(selected))
  }, [favoriteEntries, groups, category.slug, country, sportValue, brandValue, debouncedQuery])

  const favoriteGroupKeys = useMemo(() => new Set(favoriteGroups.map(group => group.key)), [favoriteGroups])
  // Contagem real de cada país (faceta do servidor), não só o que já carregou.
  const countryTotals = useMemo(
    () => new Map(countries.map(entry => [(entry.country ?? '').toUpperCase(), entry.count])),
    [countries],
  )
  const countrySections = useMemo(() => {
    const sections = new Map<string, ChannelGroup[]>()
    for (const group of groups) {
      if (favoriteGroupKeys.has(group.key)) continue
      const code = groupCountry(group)
      const section = sections.get(code) ?? []
      section.push(group)
      sections.set(code, section)
    }
    return [...sections.entries()]
      .map(([code, sectionGroups]) => ({
        code,
        label: countryLabel(code),
        groups: sortGroups(sectionGroups),
        total: countryTotals.get(code),
      }))
      // País do sistema primeiro (Brasil, para pt-BR), "Sem país" por último e
      // o resto na ordem em que o servidor pagina. Reordenar pelo nome fazia a
      // seção "Alemanha" (DE) surgir acima do que já estava na tela ao carregar
      // a página seguinte.
      .sort((left, right) => Number(right.code === homeCountry) - Number(left.code === homeCountry)
        || Number(!left.code) - Number(!right.code))
  }, [groups, favoriteGroupKeys, homeCountry, countryTotals])

  const orderedGroups = useMemo(
    () => [...favoriteGroups, ...countrySections.flatMap(section => section.groups)],
    [countrySections, favoriteGroups],
  )
  useEffect(() => { onGroupsChange?.(orderedGroups) }, [onGroupsChange, orderedGroups])

  const visibleCount = groups.length + favoriteGroups.filter(group => !groups.some(item => item.key === group.key)).length
  // O servidor conta canais; cada edição separada soma um card ao total.
  const splitCards = groups.length - serverCardCount(groups)
  const filtered = Boolean(brandFilter || sport || country || debouncedQuery || catalogActive)
  const genreOptions = useMemo(() => facetOptions(catalogFacets, 'genre'), [catalogFacets])
  const qualityOptions = useMemo(() => facetOptions(catalogFacets, 'quality'), [catalogFacets])
  const formatOptions = useMemo(() => facetOptions(catalogFacets, 'format'), [catalogFacets])
  const healthOptions = useMemo(
    () => [{ value: 'all', label: 'Todas' }, ...facetOptions(catalogFacets, 'health').filter(option => option.value !== 'ok')],
    [catalogFacets],
  )
  const adultOptions = useMemo(
    () => [{ value: '1', label: '+18' }, { value: 'all', label: 'Todas' }],
    [],
  )
  // Só o servidor com índice único manda contagens: o servidor antigo segue
  // com os filtros de antes.
  const hasCatalog = Object.keys(catalogFacets).length > 0
  // Sem filtro, o total da categoria (o mesmo número da sidebar); com filtro,
  // o que já veio do servidor, com "+" enquanto houver mais páginas.
  const countLabel = filtered
    ? (serverTotal != null ? String(serverTotal + splitCards) : loadingMore && visibleCount === 0 ? '…' : `${visibleCount}${hasMore ? '+' : ''}`)
    : String(Math.max(category.count + splitCards, visibleCount))

  return (
    <section className="mx-auto w-full max-w-[1600px] animate-fade-in" aria-label={category.title}>
      <header className="mb-4 border-b border-white/8 pb-4 sm:mb-5 sm:pb-5">
        <div className="flex flex-wrap items-center gap-3">
          <div className="h-5 w-1 flex-shrink-0 rounded-full bg-gradient-to-b from-violet-400 to-violet-700" />
          <h2 className="text-base font-black tracking-tight text-white">{category.title}</h2>
          <span className="font-mono text-xs text-ink-400">{countLabel}</span>
          {brandFilter && (
            <button
              onClick={onClearBrand}
              className="flex items-center gap-1.5 rounded-full border border-violet-400/30 bg-violet-500/15 px-3 py-1 text-xs font-bold text-violet-100 transition hover:bg-violet-500/25 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            >
              {brandFilter}<X size={13} className="text-violet-300" aria-hidden="true" />
            </button>
          )}
        </div>

        <div className="mt-3 flex flex-col gap-2.5 sm:mt-4 sm:gap-3">
          <label className="relative block max-w-xl">
            <span className="sr-only">Buscar canais em {category.title}</span>
            <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-500" aria-hidden="true" />
            <input
              value={query}
              onChange={event => setQuery(event.target.value)}
              placeholder={`Buscar em ${category.title}`}
              className="min-h-10 w-full rounded-xl border border-white/10 bg-black/20 py-2 pl-9 pr-10 text-base sm:min-h-11 sm:text-sm text-white outline-none transition placeholder:text-ink-500 focus:border-violet-400/40 focus:ring-2 focus:ring-violet-500/20"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                aria-label="Limpar busca"
                className="absolute inset-y-0 right-2 flex items-center px-2 text-ink-500 hover:text-white"
              ><X size={15} aria-hidden="true" /></button>
            )}
          </label>

          {/* No celular os filtros ficam numa faixa com rolagem lateral: em
              três linhas eles empurravam os canais para fora da primeira tela.
              A folha de opções é fixa no rodapé e não é cortada pela rolagem.
              O esmaecer da borda é uma camada por cima: `mask-image` na faixa
              recortava também a folha, que abria invisível. */}
          <div className="relative min-w-0">
          <div aria-hidden="true" data-filter-fade className="pointer-events-none absolute inset-y-0 -right-1 z-10 w-10 bg-gradient-to-l from-[#07070D] to-transparent sm:hidden" />
          <div className="-mx-1 flex items-center gap-2 overflow-x-auto px-1 pb-1 pr-8 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 sm:pb-0 sm:pr-0 [&::-webkit-scrollbar]:hidden" role="group" aria-label="Filtros">
            <FilterDropdown label="País" options={countryOptions} value={country} onChange={setCountry} />
            {sportOptions.length > 0 && (
              <FilterDropdown label="Modalidade" options={sportOptions} value={sportValue} onChange={selectSport} allLabel="Todas" />
            )}
            {brandOptions.length > 0 && onSelectBrand && (
              <FilterDropdown label="Emissora" options={brandOptions} value={brandValue} onChange={selectBrand} allLabel="Todas" />
            )}
            {hasCatalog && category.slug === 'todos' && genreOptions.length > 0 && (
              <FilterDropdown label="Categoria" options={genreOptions} value={catalogFilters.genre} onChange={value => setCatalogFilter('genre', value)} allLabel="Todas" allCount={genreOptions.reduce((sum, option) => sum + (option.count ?? 0), 0)} />
            )}
            {hasCatalog && qualityOptions.length > 0 && (
              <FilterDropdown label="Qualidade" options={qualityOptions} value={catalogFilters.quality} onChange={value => setCatalogFilter('quality', value)} allLabel="Todas" />
            )}
            {hasCatalog && formatOptions.length > 0 && (
              <FilterDropdown label="Formato" options={formatOptions} value={catalogFilters.format} onChange={value => setCatalogFilter('format', value)} allLabel="Todos" />
            )}
            {hasCatalog && (
              <FilterDropdown label="Saúde" options={healthOptions} value={catalogFilters.health} onChange={value => setCatalogFilter('health', value)} allLabel="Funcionando" />
            )}
            {hasCatalog && (
              <FilterDropdown label="Classificação" options={adultOptions} value={catalogFilters.adult} onChange={value => setCatalogFilter('adult', value)} allLabel="Livre" />
            )}
          </div>
          </div>
        </div>
      </header>

      {favoriteGroups.length > 0 && (
        <ChannelSection
          title="Favoritos"
          groups={favoriteGroups}
          onPlay={onPlay}
          onKeyDown={onArrowNav}
          accent="emerald"
          hideGroup={category.title}
        />
      )}

      <div aria-busy={loadingMore}>
        {countrySections.map(section => (
          <ChannelSection
            key={section.code || UNKNOWN_COUNTRY}
            title={section.label}
            groups={section.groups}
            total={section.total}
            onPlay={onPlay}
            onKeyDown={onArrowNav}
            hideGroup={category.title}
          />
        ))}

        {loadingMore && (
          <div className="grid gap-[var(--card-gap)]" style={GRID_STYLE} aria-hidden="true">
            {[1, 2, 3, 4, 5, 6].map(index => (
              <div key={index} className="skeleton h-[224px] w-full rounded-xl" />
            ))}
          </div>
        )}
      </div>

      {!loadingMore && visibleCount === 0 && (
        <EmptyState
          icon={<SearchX size={40} aria-hidden="true" />}
          title="Nenhum canal encontrado"
          message="Altere a busca ou os filtros. Em Saúde, “Todas” mostra também as fontes que não passaram no teste."
          actionLabel="Limpar filtros"
          onAction={() => {
            setQuery('')
            setCountry('')
            setSport('')
            setCatalogFilters(NO_FILTERS)
            onClearBrand()
          }}
        />
      )}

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

function ChannelSection({ title, groups, total, onPlay, onKeyDown, accent = 'violet', hideGroup }: {
  title: string
  groups: ChannelGroup[]
  /** Total do país no servidor; vale o maior entre ele e o já carregado. */
  total?: number
  onPlay: Props['onPlay']
  onKeyDown: React.KeyboardEventHandler<HTMLElement>
  accent?: 'violet' | 'emerald'
  hideGroup?: string
}) {
  return (
    // `content-visibility` pula layout e pintura das seções fora da tela: com
    // centenas de cards a grade não precisa de virtualização manual.
    <section className="cv-auto mb-6 sm:mb-8" aria-label={title}>
      <div className="mb-3 flex items-center gap-2">
        <div className={`h-4 w-1 rounded-full ${accent === 'emerald' ? 'bg-emerald-400' : 'bg-violet-400'}`} />
        <h3 className="text-sm font-black text-white">{title}</h3>
        <span className="font-mono text-[10px] text-ink-400">{Math.max(total ?? 0, groups.length)}</span>
      </div>
      <div className="grid gap-[var(--card-gap)]" style={GRID_STYLE} onKeyDown={onKeyDown}>
        {groups.map(group => (
          <ChannelCard key={group.key} group={group} onPlay={onPlay} layout="grid" hideGroup={hideGroup} />
        ))}
      </div>
    </section>
  )
}
