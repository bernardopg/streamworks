import { useState, useEffect, useCallback } from 'react'
import { fetchStats } from '@/api/client'
import type { StatsResponse, StatsHistoryPoint } from '@/api/client'
import { CardGridSkeleton, BlockSkeleton } from './PanelSkeleton'
import { deferEffect } from '@/lib/deferEffect'

interface Props {
  backendReady: boolean
  /** Renderizado dentro da aba Estatísticas de Operações: sem margem de página. */
  embedded?: boolean
}

function MetricCard({ label, value, hint, tone = 'violet' }: {
  label: string
  value: string | number
  hint?: string
  tone?: 'violet' | 'emerald' | 'amber' | 'red' | 'ink'
}) {
  const tones: Record<string, string> = {
    violet: 'border-violet-400/20 bg-violet-400/[0.06]',
    emerald: 'border-emerald-400/20 bg-emerald-400/[0.06]',
    amber: 'border-amber-400/20 bg-amber-400/[0.06]',
    red: 'border-red-400/20 bg-red-400/[0.06]',
    ink: 'border-white/10 bg-white/[0.03]',
  }
  return (
    <div className={`rounded-2xl border p-4 ${tones[tone]}`}>
      <div className="text-[10px] font-bold uppercase tracking-wider text-ink-500">{label}</div>
      <div className="mt-1.5 text-2xl font-black tabular-nums text-ink-50">
        {typeof value === 'number' ? value.toLocaleString('pt-BR') : value}
      </div>
      {hint && <div className="mt-0.5 text-[11px] text-ink-500">{hint}</div>}
    </div>
  )
}

/** Uma casa decimal com vírgula, como o resto da UI em pt-BR. */
function decimal(value: number): string {
  return value.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
}

function signed(value: number | null | undefined, suffix = ''): string {
  if (typeof value !== 'number') return '—'
  return `${value >= 0 ? '+' : ''}${decimal(value)}${suffix}`
}

/** Gráfico de barras SVG leve para a série histórica de taxa de sucesso (sem deps). */
function SuccessTrend({ history }: { history: StatsHistoryPoint[] }) {
  const points = history.slice(-30)
  if (points.length === 0) {
    return <div className="py-8 text-center text-sm text-ink-500">Sem histórico de validação ainda.</div>
  }
  const max = Math.max(...points.map(p => p.success_rate), 1)
  const W = 100
  const gap = 1.5
  const bw = (W - gap * (points.length - 1)) / points.length
  return (
    <div>
      <svg viewBox={`0 0 ${W} 40`} preserveAspectRatio="none" className="h-32 w-full">
        {points.map((p, i) => {
          const h = (p.success_rate / max) * 36
          const x = i * (bw + gap)
          const color = p.success_rate >= 50 ? '#34D399' : p.success_rate >= 25 ? '#FBBF24' : '#F87171'
          return (
            <rect
              key={p.date + i}
              x={x}
              y={40 - h}
              width={bw}
              height={Math.max(h, 0.5)}
              rx={0.6}
              fill={color}
              opacity={0.85}
            >
              <title>{`${p.generated_at ?? p.date}: ${decimal(p.success_rate)}% (${p.valid}/${p.total})`}</title>
            </rect>
          )
        })}
      </svg>
      <div className="mt-1.5 flex justify-between text-[10px] text-ink-500">
        <span>{points[0]?.date}</span>
        <span>último: {decimal(points[points.length - 1].success_rate)}%</span>
        <span>{points[points.length - 1]?.date}</span>
      </div>
    </div>
  )
}

export default function StatsPanel({ backendReady, embedded = false }: Props) {
  const [data, setData] = useState<StatsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    if (!backendReady) return
    setLoading(true)
    setErr(null)
    try {
      const res = await fetchStats()
      setData(res)
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [backendReady])

  useEffect(() => deferEffect(refresh), [refresh])

  const metrics = data?.stats?.metrics
  const history = data?.stats?.history ?? []
  const ranking = data?.latest_validation?.source_ranking ?? []
  const lastVal = data?.latest_validation
  const performance = data?.stats?.performance
  const sourceHealth = data?.stats?.source_health
  const durations = data?.stats?.stage_durations_seconds ?? {}
  const stageTimings = Object.entries(data?.stats?.stage_timings ?? {})
  const slowestStage = Object.entries(durations).sort((a, b) => b[1] - a[1])[0]
  const regressions = sourceHealth?.regressions ?? []
  const logoCoverage = metrics?.normalized_entries
    ? ((metrics.logos_accessible ?? 0) / metrics.normalized_entries) * 100
    : 0

  return (
    <section className={embedded ? 'space-y-5' : 'mx-[var(--page-pad)] my-5 space-y-5 desktop:my-7 desktop:space-y-6'} aria-busy={loading}>
      <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-black tracking-tight text-ink-50">Estatísticas</h1>
          <p className="text-sm text-ink-500">
            Métricas do pipeline {data?.stats?.today ? `· snapshot ${data.stats.today}` : ''}
          </p>
        </div>
        <button onClick={() => void refresh()} className="btn-ghost text-xs" disabled={loading}>
          {loading ? 'Atualizando…' : 'Atualizar'}
        </button>
      </header>

      {err && (
        <div className="rounded-xl border border-red-400/20 bg-red-400/[0.06] px-4 py-3 text-sm text-red-300">
          Falha ao carregar estatísticas: {err}
        </div>
      )}

      {!data?.generated && !loading && !err && (
        <div className="rounded-xl border border-amber-400/20 bg-amber-400/[0.06] px-4 py-3 text-sm text-amber-200">
          Nenhum snapshot gerado ainda. Rode o dashboard/validação para popular os dados.
        </div>
      )}

      {performance && (
        <div className={`rounded-2xl border px-5 py-4 ${
          performance.status === 'critical'
            ? 'border-red-400/30 bg-red-400/[0.08]'
            : performance.status === 'degraded'
              ? 'border-amber-400/30 bg-amber-400/[0.08]'
              : performance.status === 'healthy'
                ? 'border-emerald-400/25 bg-emerald-400/[0.06]'
                : 'border-sky-400/25 bg-sky-400/[0.06]'
        }`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong className="text-sm text-ink-50">
              {performance.status === 'critical' ? 'Degradação crítica' :
                performance.status === 'degraded' ? 'Catálogo degradado' :
                  performance.status === 'healthy' ? 'Catálogo saudável' : 'Baseline em formação'}
            </strong>
            <span className="text-xs font-bold tabular-nums text-ink-300">
              score {performance.quality_score ?? '—'}/100 · baseline {performance.baseline?.runs ?? 0} runs
            </span>
          </div>
          {performance.baseline?.reason === 'config_changed' && (
            // AUD-44: a queda vs. a mediana da configuração antiga não é
            // degradação; diz por que a comparação recomeçou.
            <p className="mt-2 text-xs text-sky-200">
              Baseline nova em formação: as fontes mudaram
              {typeof performance.baseline.current_config_runs === 'number'
                ? ` (${performance.baseline.current_config_runs}/${performance.baseline.config_min_runs ?? 3} runs)`
                : ''}
            </p>
          )}
          {(performance.alerts?.length ?? 0) > 0 && (
            <ul className="mt-2 space-y-1 text-xs text-ink-300">
              {performance.alerts?.map(alert => <li key={alert.code}>• {alert.message}</li>)}
            </ul>
          )}
        </div>
      )}

      {loading && !data && (
        <div className="space-y-6">
          <CardGridSkeleton cards={8} />
          <BlockSkeleton height="h-44" />
        </div>
      )}

      {metrics && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
          <MetricCard label="Fontes" value={metrics.sources_total} tone="violet" />
          <MetricCard label="Entradas mescladas" value={metrics.merged_entries.toLocaleString('pt-BR')} tone="ink" />
          <MetricCard label="Normalizadas" value={metrics.normalized_entries.toLocaleString('pt-BR')} tone="ink" />
          <MetricCard label="Validadas (vivas)" value={metrics.validated_entries.toLocaleString('pt-BR')} tone="emerald" />
          <MetricCard label="Perfis" value={metrics.profiles_total} tone="violet" />
          <MetricCard label="QoS excelentes" value={metrics.qos_excellent} tone="emerald" />
          <MetricCard label="Risco alto previsto" value={metrics.predicted_high_risk} tone="amber" />
          <MetricCard label="Canais ao vivo" value={metrics.live_channels} tone="ink" />
          <MetricCard
            label="Logos acessíveis"
            value={(metrics.logos_accessible ?? 0).toLocaleString('pt-BR')}
            hint={`${decimal(logoCoverage)}% dos streams normalizados`}
            tone="emerald"
          />
          <MetricCard
            label="Logos declaradas"
            value={(metrics.logos_declared ?? 0).toLocaleString('pt-BR')}
            hint={`${(metrics.logo_candidates_accessible ?? 0).toLocaleString('pt-BR')} ativos acessíveis`}
            tone="violet"
          />
          <MetricCard
            label="Cofre · fora da validação"
            value={(metrics.vault_resting ?? 0).toLocaleString('pt-BR')}
            hint={`${(metrics.vault_rescued ?? 0).toLocaleString('pt-BR')} resgatados de fontes aposentadas`}
            tone="amber"
          />
          <MetricCard
            label="Vs. execução anterior"
            value={signed(performance?.vs_previous?.valid_delta_pct, '%')}
            hint="streams funcionais"
            tone={(performance?.vs_previous?.valid_delta_pct ?? 0) < -8 ? 'amber' : 'emerald'}
          />
          <MetricCard
            label="Vs. mediana"
            value={signed(performance?.vs_baseline?.valid_delta_pct, '%')}
            hint={`${signed(performance?.vs_baseline?.success_rate_delta_pp, 'pp')} na taxa`}
            tone={performance?.status === 'critical' ? 'red' : performance?.status === 'degraded' ? 'amber' : 'emerald'}
          />
          <MetricCard
            label="Fetch de sources"
            value={`${sourceHealth?.fetch_ok ?? '—'}/${sourceHealth?.fetch_total ?? '—'}`}
            hint={`${sourceHealth?.fetch_failed ?? '—'} falhas · ${sourceHealth?.discovered ?? '—'} descobertas`}
            tone={(sourceHealth?.fetch_failed ?? 0) > 0 ? 'amber' : 'emerald'}
          />
          <MetricCard
            label="Etapa mais lenta"
            value={slowestStage?.[0] ?? '—'}
            hint={slowestStage ? `${decimal(slowestStage[1])} segundos` : 'duração indisponível'}
            tone="ink"
          />
        </div>
      )}

      {stageTimings.length > 0 && (
        <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-5 shadow-card backdrop-blur-2xl">
          <h2 className="mb-3 text-[11px] font-bold uppercase tracking-wider text-ink-400">Pipeline · duração e throughput por etapa</h2>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {stageTimings.map(([stage, timing]) => (
              <div key={stage} className="rounded-lg bg-white/[0.03] px-3 py-2 text-xs">
                <div className="flex justify-between gap-2"><span className="font-bold text-ink-200">{stage}</span><span className="tabular-nums text-ink-400">{timing.duration_seconds != null ? decimal(timing.duration_seconds) : '—'}s</span></div>
                <div className="mt-1 text-ink-500">{timing.items != null ? `${timing.items.toLocaleString('pt-BR')} itens` : 'sem denominador'}{timing.items_per_second != null ? ` · ${decimal(timing.items_per_second)}/s` : ''}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-5 shadow-card backdrop-blur-2xl">
        <div className="mb-3 flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
          <h2 className="text-[11px] font-bold uppercase tracking-wider text-ink-400">
            Taxa de sucesso · últimas 30 execuções
          </h2>
          {lastVal?.total_checked != null && (
            <span className="text-[11px] text-ink-500">
              última validação: {lastVal.valid ?? 0}/{lastVal.total_checked} vivos
            </span>
          )}
        </div>
        <SuccessTrend history={history} />
      </div>

      {regressions.length > 0 && (
        <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-5 shadow-card backdrop-blur-2xl">
          <h2 className="mb-3 text-[11px] font-bold uppercase tracking-wider text-ink-400">
            Maiores regressões · comparação com a execução anterior
          </h2>
          <div className="max-h-72 space-y-1 overflow-y-auto pr-1">
            {regressions.slice(0, 20).map((row) => (
              <div key={row.source} className="grid grid-cols-[minmax(0,1fr)_auto_auto_auto] items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-white/[0.03]">
                <span className="truncate text-sm text-ink-200" title={row.source}>{row.source}</span>
                <span className="text-[11px] tabular-nums text-ink-500">{row.valid}/{row.total}</span>
                <span className="text-xs font-bold tabular-nums text-red-300">{signed(row.valid_delta)}</span>
                <span className="w-16 text-right text-xs tabular-nums text-red-300">{signed(row.rate_delta_pp, 'pp')}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {ranking.length > 0 && (
        <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-5 shadow-card backdrop-blur-2xl">
          <h2 className="mb-3 text-[11px] font-bold uppercase tracking-wider text-ink-400">
            Ranking de fontes · validação mais recente
          </h2>
          <div className="max-h-80 space-y-1 overflow-y-auto pr-1">
            {ranking.slice(0, 40).map((r, i) => {
              const rate = r.success_rate ?? (r.total ? (r.valid / r.total) * 100 : 0)
              return (
                <div key={r.source + i} className="flex items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-white/[0.03]">
                  <span className="w-6 text-right text-[11px] tabular-nums text-ink-500">{i + 1}</span>
                  <span className="flex-1 truncate text-sm text-ink-200" title={r.source}>{r.source}</span>
                  <span className="text-[11px] tabular-nums text-ink-500">{r.valid}/{r.total}</span>
                  <span className={`w-14 text-right text-xs font-bold tabular-nums ${
                    rate >= 50 ? 'text-emerald-300' : rate >= 25 ? 'text-amber-300' : 'text-red-300'
                  }`}>
                    {rate.toFixed(0)}%
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </section>
  )
}
