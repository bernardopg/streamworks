import { useCallback, useEffect, useMemo, useState } from 'react'
import type { Category } from '@/types'

const STORAGE_KEY = 'iptv_sidebar_preferences_v1'

export interface CustomSidebarCategory {
  id: string
  title: string
  sourceSlugs: string[]
}

export interface StoredPreferences {
  order: string[]
  hidden: string[]
  custom: CustomSidebarCategory[]
  renamed: Record<string, string>
}

const EMPTY: StoredPreferences = { order: [], hidden: [], custom: [], renamed: {} }

export function readPreferences(remote?: StoredPreferences): StoredPreferences {
  try {
    const value = remote ?? JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '') as Partial<StoredPreferences>
    return {
      order: Array.isArray(value.order) ? value.order.filter(v => typeof v === 'string') : [],
      hidden: Array.isArray(value.hidden) ? value.hidden.filter(v => typeof v === 'string') : [],
      custom: Array.isArray(value.custom)
        ? value.custom.filter(item => item && typeof item.id === 'string' && typeof item.title === 'string' && Array.isArray(item.sourceSlugs) && item.sourceSlugs.every((slug: unknown) => typeof slug === 'string'))
        : [],
      renamed: value.renamed && typeof value.renamed === 'object' ? Object.fromEntries(Object.entries(value.renamed).filter(([,name]) => typeof name === 'string')) : {},
    }
  } catch {
    return EMPTY
  }
}

export function customCategorySlug(id: string): string {
  return `custom-${id}`
}

export function useSidebarPreferences(categories: Category[], remote?: StoredPreferences, sync?: (value: StoredPreferences) => void) {
  const [local, setLocal] = useState<StoredPreferences>(() => readPreferences())
  const preferences = useMemo(() => remote ? readPreferences(remote) : local, [remote, local])
  const setPreferences = useCallback((update: (previous: StoredPreferences) => StoredPreferences) => {
    if (sync) sync(update(preferences))
    else setLocal(update)
  }, [preferences, sync])

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(preferences))
  }, [preferences])

  const allCategories = useMemo(() => {
    const customCategories: Category[] = preferences.custom.map(item => ({
      slug: customCategorySlug(item.id),
      title: item.title,
      count: item.sourceSlugs.reduce(
        (total, slug) => total + (categories.find(category => category.slug === slug)?.count ?? 0),
        0,
      ),
    }))
    const bySlug = new Map([...categories, ...customCategories].map(category => [
      category.slug,
      { ...category, title: preferences.renamed?.[category.slug]?.trim() || category.title },
    ]))
    const ordered = preferences.order.filter(slug => bySlug.has(slug))
    for (const category of [...categories, ...customCategories]) {
      if (!ordered.includes(category.slug)) ordered.push(category.slug)
    }
    return ordered.map(slug => bySlug.get(slug)!).filter(Boolean)
  }, [categories, preferences.custom, preferences.order, preferences.renamed])

  const visibleCategories = useMemo(
    () => allCategories.filter(category => !preferences.hidden.includes(category.slug)),
    [allCategories, preferences.hidden],
  )

  const setVisible = useCallback((slug: string, visible: boolean) => {
    setPreferences(previous => ({
      ...previous,
      hidden: visible
        ? previous.hidden.filter(item => item !== slug)
        : [...new Set([...previous.hidden, slug])],
    }))
  }, [setPreferences])

  const move = useCallback((slug: string, direction: -1 | 1) => {
    setPreferences(previous => {
      const available = allCategories.map(category => category.slug)
      const order = [...previous.order.filter(item => available.includes(item))]
      for (const item of available) if (!order.includes(item)) order.push(item)
      const index = order.indexOf(slug)
      const target = index + direction
      if (index < 0 || target < 0 || target >= order.length) return previous
      ;[order[index], order[target]] = [order[target], order[index]]
      return { ...previous, order }
    })
  }, [allCategories, setPreferences])

  const addCustom = useCallback((title: string, sourceSlugs: string[]) => {
    const cleanTitle = title.trim()
    if (!cleanTitle || sourceSlugs.length === 0) return false
    const id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`
    setPreferences(previous => {
      const order = previous.order.filter(slug => allCategories.some(category => category.slug === slug))
      for (const category of allCategories) if (!order.includes(category.slug)) order.push(category.slug)
      return {
        ...previous,
        custom: [...previous.custom, { id, title: cleanTitle, sourceSlugs: [...new Set(sourceSlugs)] }],
        order: [...order, customCategorySlug(id)],
      }
    })
    return true
  }, [allCategories, setPreferences])

  const removeCustom = useCallback((id: string) => {
    const slug = customCategorySlug(id)
    setPreferences(previous => {
      const renamed = { ...previous.renamed }
      delete renamed[slug]
      return {
        ...previous,
        custom: previous.custom.filter(item => item.id !== id),
        order: previous.order.filter(item => item !== slug),
        hidden: previous.hidden.filter(item => item !== slug),
        renamed,
      }
    })
  }, [setPreferences])

  const rename = useCallback((slug: string, title: string) => {
    const cleanTitle = title.trim()
    if (!cleanTitle) return false
    setPreferences(previous => ({
      ...previous,
      renamed: { ...previous.renamed, [slug]: cleanTitle },
    }))
    return true
  }, [setPreferences])

  return {
    preferences,
    allCategories,
    visibleCategories,
    setVisible,
    move,
    addCustom,
    removeCustom,
    rename,
  }
}
