import { useEffect, useState } from 'react'
import type { RunInsights } from '@/types'
import { fetchRunInsights } from '@/api/client'

interface Props {
  backendReady: boolean
}

function formatCount(value: number): string {
  return new Intl.NumberFormat('pt-BR').format(value)
}

function Metric({ value, label, accent }: { value: string; label: string; accent?: string }) {
  return (
    <div className="min-w-0 border-l border-white/10 pl-4 first:border-l-0 first:pl-0">
      <div className={`truncate text-lg font-black leading-none ${accent ?? 'text-white'}`}>{value}</div>
      <div className="mt-1 text-[10px] font-bold uppercase tracking-[0.18em] text-ink-500">{label}</div>
    </div>
  )
}

/** Painel de enriquecimento do último pipeline run (D10/D11).
 *
 * Mostra herança de logo entre canais irmãos e a distribuição das categorias
 * canônicas publicadas no group-title. Dados vêm de /api/run-insights, que lê
 * logo_report.json e normalize.json do último run. */
export default function RunInsightsPanel({ backendReady }: Props) {
  const [insights, setInsights] = useState<RunInsights | null>(null)

  useEffect(() => {
    if (!backendReady) return
    let cancelled = false
    fetchRunInsights()
      .then(data => {
        if (!cancelled) setInsights(data)
      })
      .catch(() => {
        /* backend may still be warming up */
      })
    return () => {
      cancelled = true
    }
  }, [backendReady])

  if (!insights || !insights.ok) {
    return (
      <div className="flex flex-col gap-3 text-sm text-ink-500" aria-label="Insights do último run">
        <p className="text-ink-500">
          Sem relatório de enriquecimento disponível. Os dados aparecem depois do
          primeiro pipeline run com categorias canônicas (D11) e herança de logo (D10).
        </p>
      </div>
    )
  }

  const logos = insights.logos
  const categories = insights.categories
  const reuseGain =
    logos && logos.streams_with_logo_after_reuse > logos.streams_with_accessible_logo
      ? logos.streams_with_logo_after_reuse - logos.streams_with_accessible_logo
      : 0

  return (
    <div className="flex flex-col gap-5" aria-label="Insights do último run">
      {insights.date && (
        <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-500">
          Run de {insights.date}
        </p>
      )}

      {logos && (
        <div>
          <h3 className="mb-2 text-[10px] font-black uppercase tracking-[0.2em] text-violet-300">
            Logos
          </h3>
          <div className="flex items-center gap-4 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            <Metric value={formatCount(logos.streams_with_accessible_logo)} label="direto acessível" />
            {logos.sibling_reuse_enabled ? (
              <Metric
                value={`+${formatCount(logos.reused_from_sibling)}`}
                label="herdado de irmão"
                accent="text-emerald-300"
              />
            ) : (
              <Metric value="—" label="herança desligada" />
            )}
            <Metric
              value={formatCount(logos.streams_with_logo_after_reuse)}
              label="cobertura final"
              accent={reuseGain > 0 ? 'text-emerald-300' : undefined}
            />
            <Metric value={formatCount(logos.adopted_logos)} label="adotadas" />
          </div>
          {logos.sibling_reuse_enabled && (
            <p className="mt-2 text-xs text-ink-500">
              Mesmo canal de outra fonte herdou a logo já verificada — sem nova requisição.
            </p>
          )}
        </div>
      )}

      {categories && (
        <div>
          <h3 className="mb-2 text-[10px] font-black uppercase tracking-[0.2em] text-violet-300">
            Categorias canônicas
          </h3>
          {categories.canonical_groups ? (
            <>
              <div className="mb-3 flex items-center gap-4 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                <Metric value={formatCount(categories.distinct_groups)} label="rótulos distintos" />
                <Metric value={formatCount(categories.canonical_groups_applied)} label="regravados" />
              </div>
              {categories.top_groups.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {categories.top_groups.map(([name, count]) => (
                    <span
                      key={name}
                      className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[11px] text-ink-300"
                      title={`${formatCount(count)} canais`}
                    >
                      <span className="font-semibold text-white">{name}</span>
                      <span className="text-ink-500">{formatCount(count)}</span>
                    </span>
                  ))}
                </div>
              )}
            </>
          ) : (
            <p className="text-xs text-ink-500">
              Categorias canônicas desligadas (<code className="text-ink-400">IPTV_CANONICAL_GROUPS=0</code>).
              O group-title exibido é o cru declarado por cada fonte.
            </p>
          )}
        </div>
      )}
    </div>
  )
}
