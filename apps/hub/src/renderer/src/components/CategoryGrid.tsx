import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Category, Channel, ChannelGroup, ChannelVariant } from '@/types'
import { fetchChannelGroups } from '@/api/client'
import ChannelCard from './ChannelCard'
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
}

export default function CategoryGrid({
  category,
  groups: initialGroups,
  countries: initialCountries = EMPTY_COUNTRIES,
  brandFilter,
  onPlay,
  onClearBrand,
}: Props) {
  const { favorites } = useAppContext()
  const sentinelRef = useRef<HTMLDivElement>(null)
  const loadingMoreRef = useRef(false)
  const onArrowNav = useArrowNav('grid')
  const [groups, setGroups] = useState(() => uniqueGroups(initialGroups))
  const [countries, setCountries] = useState(initialCountries)
  const [country, setCountry] = useState('')
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [loadingMore, setLoadingMore] = useState(false)
  const [hasMore, setHasMore] = useState(category.count > initialGroups.length)

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 220)
    return () => window.clearTimeout(timer)
  }, [query])

  useEffect(() => {
    if (brandFilter || country || debouncedQuery) return
    const uniqueInitialGroups = uniqueGroups(initialGroups)
    setGroups(uniqueInitialGroups)
    setCountries(initialCountries)
    setHasMore(category.count > uniqueInitialGroups.length)
  }, [category.slug, category.count, initialGroups, initialCountries, brandFilter, country, debouncedQuery])

  useEffect(() => {
    if (!brandFilter && !country && !debouncedQuery) return
    let cancelled = false
    loadingMoreRef.current = true
    setGroups([])
    setHasMore(false)
    setLoadingMore(true)
    fetchChannelGroups({
      category: category.slug,
      brand: brandFilter ?? undefined,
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
  }, [category.slug, brandFilter, country, debouncedQuery])

  const loadMore = useCallback(async () => {
    if (loadingMoreRef.current || !hasMore) return
    loadingMoreRef.current = true
    setLoadingMore(true)
    try {
      const currentLength = groups.length
      const response = await fetchChannelGroups({
        category: category.slug,
        brand: brandFilter ?? undefined,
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
  }, [brandFilter, category.slug, country, debouncedQuery, groups.length, hasMore])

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
      ...entry,
      value: entry.country || UNKNOWN_COUNTRY,
      label: countryLabel(entry.country),
    }))
    .sort((left, right) => left.label.localeCompare(right.label, 'pt-BR', { sensitivity: 'base' })), [countries])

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
        if (brandFilter && !channel.title.toLocaleUpperCase('pt-BR').includes(brandFilter.toLocaleUpperCase('pt-BR'))) return false
        if (debouncedQuery && !channel.title.toLocaleLowerCase('pt-BR').includes(debouncedQuery.toLocaleLowerCase('pt-BR'))) return false
        return true
      })
      .map(channel => byVariant.get(channel.id) ?? channelToGroup(channel))

    return sortGroups(uniqueGroups(selected))
  }, [favorites, groups, category.slug, country, brandFilter, debouncedQuery])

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

          <div className="flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden" aria-label="Filtrar por país">
            <CountryButton active={!country} label="Todos" count={countries.reduce((sum, item) => sum + item.count, 0)} onClick={() => setCountry('')} />
            {countryOptions.map(option => (
              <CountryButton
                key={option.value}
                active={country === option.value}
                label={`${countryFlag(option.country) ?? '◌'} ${option.label}`}
                count={option.count}
                onClick={() => setCountry(option.value)}
              />
            ))}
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

function CountryButton({ active, label, count, onClick }: {
  active: boolean
  label: string
  count: number
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex min-h-10 flex-shrink-0 items-center gap-2 rounded-full border px-3 py-2 text-xs font-bold transition ${
        active
          ? 'border-violet-400/40 bg-violet-500/20 text-violet-100'
          : 'border-white/10 bg-white/[0.025] text-ink-400 hover:border-white/20 hover:text-white'
      }`}
    >
      <span>{label}</span>
      <span className="font-mono text-[10px] text-ink-600">{count}</span>
    </button>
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
