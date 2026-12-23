import { useEffect, useMemo, useState } from 'react'
import { lookupChannelGroups } from '@/api/client'
import type { ChannelGroup } from '@/types'
import type { FavoriteEntry } from '@/lib/library'
import { channelToGroup, favoriteLookupKeys, resolveFavorite } from '@/lib/groups'

/**
 * Favoritos como grupos atuais do catálogo publicado. Enquanto o backend não
 * responde (ou quando o canal saiu do catálogo), usa a cópia guardada no
 * favorito — que pode ter uma URL antiga, mas mantém o item visível.
 */
export function useFavoriteGroups(
  entries: FavoriteEntry[],
  enabled: boolean,
  onResolved?: (groups: Record<string, ChannelGroup>) => void,
): ChannelGroup[] {
  const [resolved, setResolved] = useState<Record<string, ChannelGroup>>({})
  useEffect(() => {
    if (!enabled || entries.length === 0) return
    let cancelled = false
    lookupChannelGroups(favoriteLookupKeys(entries))
      .then(groups => {
        if (cancelled) return
        const editions: Record<string, ChannelGroup> = {}
        for (const entry of entries) {
          const edition = resolveFavorite(entry, groups)
          if (edition) editions[entry.key] = edition
        }
        setResolved(editions)
        onResolved?.(editions)
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [enabled, entries, onResolved])

  return useMemo(() => {
    const seen = new Set<string>()
    const groups: ChannelGroup[] = []
    for (const entry of entries) {
      const group = resolved[entry.key] ?? { ...channelToGroup(entry.channel), key: entry.key }
      // Dois favoritos antigos (variantes) do mesmo canal resolvem no mesmo grupo.
      if (seen.has(group.key)) continue
      seen.add(group.key)
      groups.push(group)
    }
    return groups
  }, [entries, resolved])
}
