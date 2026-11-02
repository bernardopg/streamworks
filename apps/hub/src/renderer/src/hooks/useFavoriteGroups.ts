import { useEffect, useMemo, useState } from 'react'
import { lookupChannelGroups } from '@/api/client'
import type { ChannelGroup } from '@/types'
import type { FavoriteEntry } from '@/lib/library'
import { channelToGroup } from '@/lib/groups'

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
  const keys = useMemo(() => entries.map(entry => entry.key).join(','), [entries])

  useEffect(() => {
    if (!enabled || !keys) return
    let cancelled = false
    lookupChannelGroups(keys.split(','))
      .then(groups => {
        if (cancelled) return
        setResolved(groups)
        onResolved?.(groups)
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [enabled, keys, onResolved])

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
