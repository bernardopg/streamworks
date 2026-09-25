import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Category, Channel, ChannelGroup, ChannelVariant } from '@/types'
import { fetchCategoryBrands, fetchChannelGroups } from '@/api/client'
import type { CategoryBrandsResponse } from '@/api/client'
import ChannelCard from './ChannelCard'
import FilterDropdown from './FilterDropdown'
import EmptyState from './EmptyState'
import { useArrowNav } from '@/hooks/useArrowNav'
import { useAppContext } from '@/context/AppContext'
import { channelToGroup } from '@/lib/groups'
import { countryFlag, countryName } from '@/lib/country'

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
  return (group.country ?? group.primary.catalog?.country ?? '').trim().toUpperCase()
}

function countryLabel(code: string): string {
  return countryName(code) ?? 'Outros países'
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
}

type Facet = CategoryBrandsResponse['brands'][number]

export default function CategoryGrid({
  category,
  groups: initialGroups,
  countries: initialCountries = EMPTY_COUNTRIES,
  brandFilter,
  onPlay,
  onClearBrand,
  onSelectBrand,
}: Props) {
  const { favorites } = useAppContext()
  const sentinelRef = useRef<HTMLDivElement>(null)
  const loadingMoreRef = useRef(false)
  const onArrowNav = useArrowNav('grid')
  const [groups, setGroups] = useState(() => uniqueGroups(initialGroups))
  const [countries, setCountries] = useState(initialCountries)
  const [country, setCountry] = useState('')
  const [sport, setSport] = useState('')
  const [facets, setFacets] = useState<Facet[]>([])
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [loadingMore, setLoadingMore] = useState(false)
  const [hasMore, setHasMore] = useState(category.count > initialGroups.length)

  useEffect(() => {
    let cancelled = false
    fetchCategoryBrands(category.slug)
      .then(response => { if (!cancelled && response.ok) setFacets(response.brands) })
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

  useEffect(() => {
    if (brandFilter || sport || country || debouncedQuery) return
    const uniqueInitialGroups = uniqueGroups(initialGroups)
    setGroups(uniqueInitialGroups)
    setCountries(initialCountries)
    setHasMore(category.count > uniqueInitialGroups.length)
  }, [category.slug, category.count, initialGroups, initialCountries, brandFilter, sport, country, debouncedQuery])

  useEffect(() => {
    if (!brandFilter && !sport && !country && !debouncedQuery) return
    let cancelled = false
    loadingMoreRef.current = true
    setGroups([])
    setHasMore(false)
    setLoadingMore(true)
    fetchChannelGroups({
      category: category.slug,
      brand: brandFilter ?? undefined,
      sport: sport || undefined,
      country: country || undefined,
      q: debouncedQuery || undefined,
      sort: 'country',
      limit: 60,
    })
      .then(response => {
        if (cancelled || !response.ok) return
        const unique = uniqueGroups(response.groups)
        setGroups(unique)
        setCountries(response.countries ?? [])
        setHasMore(unique.length < response.total)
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
  }, [category.slug, brandFilter, sport, country, debouncedQuery])

  const loadMore = useCallback(async () => {
    if (loadingMoreRef.current || !hasMore) return
    loadingMoreRef.current = true
    setLoadingMore(true)
    try {
      const currentLength = groups.length
      const response = await fetchChannelGroups({
        category: category.slug,
        brand: brandFilter ?? undefined,
        sport: sport || undefined,
        country: country || undefined,
        q: debouncedQuery || undefined,
        sort: 'country',
        limit: 60,
        offset: currentLength,
      })
      if (response.ok && response.groups.length > 0) {
        setGroups(previous => uniqueGroups([...previous, ...response.groups]))
        setCountries(response.countries ?? [])
        setHasMore(currentLength + response.groups.length < response.total)
      } else {
        setHasMore(false)
      }
    } catch {
      setHasMore(false)
    } finally {
      loadingMoreRef.current = false
      setLoadingMore(false)
    }
  }, [brandFilter, sport, category.slug, country, debouncedQuery, groups.length, hasMore])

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
      icon: countryFlag(entry.country) ?? '◌',
      count: entry.count,
    }))
    .sort((left, right) => left.label.localeCompare(right.label, 'pt-BR', { sensitivity: 'base' })), [countries])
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
    const byVariant = new Map<string, ChannelGroup>()
    for (const group of groups) {
      for (const variant of group.variants) byVariant.set(variant.id, group)
    }

    const selected = favorites
      .filter(channel => {
        const belongsToCategory = channel.categories?.includes(category.slug) || byVariant.has(channel.id)
        if (!belongsToCategory) return false
        const code = (channel.catalog?.country ?? '').toUpperCase()
        if (country && (country === UNKNOWN_COUNTRY ? code !== '' : code !== country)) return false
        // Favorito não carrega modalidade: só entra se o servidor o devolveu.
        if (sportValue && !byVariant.has(channel.id)) return false
        if (brandValue && !channel.title.toLocaleUpperCase('pt-BR').includes(brandValue.toLocaleUpperCase('pt-BR'))) return false
        if (debouncedQuery && !channel.title.toLocaleLowerCase('pt-BR').includes(debouncedQuery.toLocaleLowerCase('pt-BR'))) return false
        return true
      })
      .map(channel => byVariant.get(channel.id) ?? channelToGroup(channel))

    return sortGroups(uniqueGroups(selected))
  }, [favorites, groups, category.slug, country, sportValue, brandValue, debouncedQuery])

  const favoriteGroupKeys = useMemo(() => new Set(favoriteGroups.map(group => group.key)), [favoriteGroups])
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
      .map(([code, sectionGroups]) => ({ code, label: countryLabel(code), groups: sortGroups(sectionGroups) }))
      .sort((left, right) => left.label.localeCompare(right.label, 'pt-BR', { sensitivity: 'base' }))
  }, [groups, favoriteGroupKeys])

  const visibleCount = groups.length + favoriteGroups.filter(group => !groups.some(item => item.key === group.key)).length

  return (
    <section className="mx-auto w-full max-w-[1600px] animate-fade-in" aria-label={category.title}>
      <header className="mb-5 border-b border-white/8 pb-5">
        <div className="flex flex-wrap items-center gap-3">
          <div className="h-5 w-1 flex-shrink-0 rounded-full bg-gradient-to-b from-violet-400 to-violet-700" />
          <h2 className="text-base font-black tracking-tight text-white">{category.title}</h2>
          <span className="font-mono text-xs text-ink-700">{visibleCount}{hasMore ? '+' : ''}</span>
          {brandFilter && (
            <button
              onClick={onClearBrand}
              className="flex items-center gap-1.5 rounded-full border border-violet-400/30 bg-violet-500/15 px-3 py-1 text-xs font-bold text-violet-100 transition hover:bg-violet-500/25 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            >
              {brandFilter}<span className="text-violet-300">✕</span>
            </button>
          )}
        </div>

        <div className="mt-4 flex flex-col gap-3">
          <label className="relative block max-w-xl">
            <span className="sr-only">Buscar canais em {category.title}</span>
            <span className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-ink-600">⌕</span>
            <input
              value={query}
              onChange={event => setQuery(event.target.value)}
              placeholder={`Buscar em ${category.title}`}
              className="min-h-11 w-full rounded-xl border border-white/10 bg-black/20 py-2 pl-9 pr-10 text-sm text-white outline-none transition placeholder:text-ink-700 focus:border-violet-400/40 focus:ring-2 focus:ring-violet-500/20"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                aria-label="Limpar busca"
                className="absolute inset-y-0 right-2 px-2 text-ink-600 hover:text-white"
              >✕</button>
            )}
          </label>

          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filtros">
            <FilterDropdown label="País" options={countryOptions} value={country} onChange={setCountry} />
            {sportOptions.length > 0 && (
              <FilterDropdown label="Modalidade" options={sportOptions} value={sportValue} onChange={selectSport} allLabel="Todas" />
            )}
            {brandOptions.length > 0 && onSelectBrand && (
              <FilterDropdown label="Emissora" options={brandOptions} value={brandValue} onChange={selectBrand} allLabel="Todas" />
            )}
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
        />
      )}

      <div aria-busy={loadingMore}>
        {countrySections.map(section => (
          <ChannelSection
            key={section.code || UNKNOWN_COUNTRY}
            title={`${countryFlag(section.code) ?? '◌'} ${section.label}`}
            groups={section.groups}
            onPlay={onPlay}
            onKeyDown={onArrowNav}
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
          icon="⊘"
          title="Nenhum canal encontrado"
          message="Altere a busca, o país ou a emissora selecionada."
          actionLabel="Limpar filtros"
          onAction={() => {
            setQuery('')
            setCountry('')
            setSport('')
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

function ChannelSection({ title, groups, onPlay, onKeyDown, accent = 'violet' }: {
  title: string
  groups: ChannelGroup[]
  onPlay: Props['onPlay']
  onKeyDown: React.KeyboardEventHandler<HTMLElement>
  accent?: 'violet' | 'emerald'
}) {
  return (
    <section className="mb-8" aria-label={title}>
      <div className="mb-3 flex items-center gap-2">
        <div className={`h-4 w-1 rounded-full ${accent === 'emerald' ? 'bg-emerald-400' : 'bg-violet-400'}`} />
        <h3 className="text-sm font-black text-white">{title}</h3>
        <span className="font-mono text-[10px] text-ink-700">{groups.length}</span>
      </div>
      <div className="grid gap-[var(--card-gap)]" style={GRID_STYLE} onKeyDown={onKeyDown}>
        {groups.map(group => (
          <ChannelCard key={group.key} group={group} onPlay={onPlay} layout="grid" />
        ))}
      </div>
    </section>
  )
}
