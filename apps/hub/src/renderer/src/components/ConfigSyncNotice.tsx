import { useEffect, useState } from 'react'
import { getConfigSync } from '@/api/client'
import type { ConfigSyncStatus } from '@/api/client'

const REFRESH_MS = 15_000
const KIND_LABEL: Record<string, string> = {
  sources: 'Fontes', vod_sources: 'Fontes do Cinema', filters: 'Filtros', blocked_hosts: 'Hosts bloqueados',
  logo_aliases: 'Aliases de logo', epgs: 'EPGs', discovery_seeds: 'Descoberta',
  'runtime-settings': 'Ajustes', gui_settings: 'Configuração avançada',
}

/**
 * AUD-36: quando o servidor só publica, a alteração salva aqui ainda viaja até
 * a máquina que roda os jobs, e lá pode ser recusada. Some quando não há nada
 * pendente e em instalação de uma máquina só.
 */
export default function ConfigSyncNotice({ backendReady }: { backendReady: boolean }) {
  const [sync, setSync] = useState<ConfigSyncStatus | null>(null)
  useEffect(() => {
    if (!backendReady) return undefined
    let active = true
    let timer = 0
    const load = () => {
      getConfigSync()
        .then(next => {
          if (!active) return
          setSync(next)
          if (next.enabled) timer = window.setTimeout(load, REFRESH_MS)
        })
        .catch(() => { /* servidor antigo ou fora do ar: sem aviso */ })
    }
    load()
    return () => { active = false; window.clearTimeout(timer) }
  }, [backendReady])

  if (!sync?.enabled || (sync.pending === 0 && sync.rejected.length === 0)) return null
  return (
    <div className="space-y-2 rounded-xl border border-amber-300/25 bg-amber-300/[0.07] px-4 py-3 text-sm text-amber-100 [overflow-wrap:anywhere]">
      {sync.pending > 0 && (
        <p role="status">
          {sync.pending === 1 ? '1 alteração a caminho' : `${sync.pending} alterações a caminho`} da máquina que roda os jobs. Valem no primeiro job depois de chegar.
        </p>
      )}
      {sync.rejected.length > 0 && (
        <div role="alert">
          <p className="font-bold">Alterações recusadas e desfeitas:</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {sync.rejected.map((row, index) => (
              <li key={`${row.at}/${index}`}>{[KIND_LABEL[row.kind] ?? row.kind, row.id].filter(Boolean).join(' · ')}: {row.error}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
