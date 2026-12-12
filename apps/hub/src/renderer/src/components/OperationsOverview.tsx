import { useCallback, useEffect, useState } from 'react'
import { fetchOperationsOverview } from '@/api/client'
import { formatDuration, relativeTime } from '@/lib/format'
import type { ClassificationOverview, LatencyOverview, OperationsOverviewResponse, OperationsRun, VersionsOverview } from '@/types'
import { deferEffect } from '@/lib/deferEffect'

const RUN_LABELS: Record<string, string> = {
  daily: 'Pipeline daily',
  full: 'Validação completa',
  vod: 'Pipeline VOD',
  'vod-enrich': 'Capas e fichas (TMDB)',
}

function Card({ title, aside, children }: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-white/10 bg-white/[0.02] p-4" aria-label={title}>
      <header className="mb-3 flex items-center justify-between gap-3">
        <h3 className="text-[11px] font-black uppercase tracking-[0.18em] text-ink-400">{title}</h3>
        {aside}
      </header>
      {children}
    </section>
  )
}

function Badge({ tone, children }: { tone: 'ok' | 'warn' | 'bad' | 'off'; children: React.ReactNode }) {
  const tones = {
    ok: 'border-emerald-400/20 bg-emerald-400/10 text-emerald-300',
    warn: 'border-amber-400/20 bg-amber-400/10 text-amber-300',
    bad: 'border-red-400/25 bg-red-400/10 text-red-300',
    off: 'border-white/10 bg-white/[0.03] text-ink-500',
  }
  return (
    <span className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-[10px] font-black uppercase tracking-[0.12em] ${tones[tone]}`}>
      {children}
    </span>
  )
}

function runTone(status: string | undefined): 'ok' | 'warn' | 'bad' | 'off' {
  if (!status) return 'off'
  if (/success|ok|done|completed/.test(status)) return 'ok'
  if (/fail|error|timeout/.test(status)) return 'bad'
  return 'warn'
}

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1 text-xs">
      <span className="text-ink-500">{label}</span>
      <span className="min-w-0 truncate text-right font-semibold text-ink-200">{value}</span>
    </div>
  )
}

function RunLine({ kind, run }: { kind: string; run: OperationsRun }) {
  const when = run.finished_at || run.started_at
  const duration = typeof run.duration === 'number' ? formatDuration(run.duration) : run.duration
  return (
    <li className="flex items-center justify-between gap-3 border-b border-white/5 py-2 last:border-b-0">
      <div className="min-w-0">
        <div className="text-sm font-bold text-ink-100">{RUN_LABELS[kind] ?? kind}</div>
        <div className="truncate text-[11px] text-ink-500">
          {[run.preset, duration, when && relativeTime(when), run.requested_by && `por ${run.requested_by}`]
            .filter(Boolean)
            .join(' · ')}
        </div>
      </div>
      <Badge tone={runTone(run.status)}>{run.status ?? '—'}</Badge>
    </li>
  )
}

const DERIVATIVE_LABELS: Record<string, string> = {
  'country-playlist': 'Playlist do Brasil',
  'channel-index': 'Índice de canais',
  'index-check': 'Conferência do índice',
  // AUD-45: mesmos nomes do `step` de tools/ci/post_publish.sh; passo sem
  // rótulo aparece com o nome cru.
  funnel: 'Funil do run',
  'classification-audit': 'Auditoria da classificação',
}

function shortRev(value: string | null | undefined, size = 12): string {
  return value ? value.slice(0, size) : '—'
}

function VersionsCard({ versions }: { versions: VersionsOverview }) {
  const { compute, index, derivatives, metadata, warnings } = versions
  const steps = Object.entries(derivatives?.steps ?? {})
  return (
    <Card
      title="Versões"
      aside={warnings.length
        ? <Badge tone="warn">{warnings.length === 1 ? '1 divergência' : `${warnings.length} divergências`}</Badge>
        : <Badge tone="ok">alinhado</Badge>}
    >
      <div className="grid gap-x-6 desktop:grid-cols-2">
        <div>
          <Row label="Código do host" value={<span className="font-mono">{shortRev(versions.code_revision)}</span>} />
          <Row label="Imagem do cálculo" value={<span className="font-mono">{shortRev(compute?.image_revision)}</span>} />
          {compute?.main ? <Row label="Main publicado" value={<span className="font-mono">{shortRev(compute.main)}</span>} /> : null}
          <Row
            label="Checkout do cálculo"
            value={compute
              ? <span className="font-mono">{shortRev(compute.checkout)}{compute.branch ? ` · ${compute.branch}` : ''}{compute.dirty ? ' · alterado' : ''}</span>
              : '—'}
          />
        </div>
        <div>
          <Row label="Snapshot publicado" value={<span className="font-mono">{shortRev(versions.published_run_id, 8)}</span>} />
          <Row
            label="Índice de canais"
            value={index
              ? <span><span className="font-mono">{shortRev(index.run_id, 8)}</span>{index.cards != null ? ` · ${index.cards.toLocaleString('pt-BR')} cards` : ''}{index.built_at ? ` · ${relativeTime(index.built_at)}` : ''}</span>
              : 'ausente'}
          />
          {metadata
            ? (
                <Row
                  label="Fichas do Cinema"
                  value={metadata.available
                    ? <span>{(metadata.movies ?? 0).toLocaleString('pt-BR')} filmes · {(metadata.series ?? 0).toLocaleString('pt-BR')} séries{metadata.updated_at ? ` · ${relativeTime(metadata.updated_at)}` : ''}</span>
                    : 'ausentes'}
                />
              )
            : null}
          <Row
            label="Derivados"
            value={derivatives
              ? <Badge tone={derivatives.status === 'failed' ? 'bad' : 'ok'}>{derivatives.status === 'failed' ? 'falharam' : 'ok'}</Badge>
              : '—'}
          />
        </div>
      </div>
      {steps.length > 0 && (
        <ul className="mt-2 flex flex-wrap gap-2" aria-label="Passos dos derivados">
          {steps.map(([name, step]) => (
            <li key={name} className="text-[11px] text-ink-400">
              <Badge tone={step.status === 'failed' ? 'bad' : 'ok'}>{DERIVATIVE_LABELS[name] ?? name}</Badge>
              {step.detail ? <span className="ml-1 font-mono text-ink-500">{step.detail}</span> : null}
            </li>
          ))}
        </ul>
      )}
      {warnings.length > 0 && (
        <ul role="alert" className="mt-3 space-y-1 rounded-lg border border-amber-400/20 bg-amber-400/[0.05] p-3 text-xs text-amber-200">
          {warnings.map(warning => <li key={warning}>{warning}</li>)}
        </ul>
      )}
    </Card>
  )
}

const FINDING_LABELS: Record<string, string> = {
  index_family_outside_genre: 'Família fora da prateleira',
  keyword_cross_category: 'Palavra-chave em outra categoria',
}

function ClassificationCard({ audit }: { audit: ClassificationOverview }) {
  if (!audit.available) {
    return (
      <Card title="Classificação" aside={<Badge tone="off">sem relatório</Badge>}>
        <p className="text-xs text-ink-500">O run publicado ainda não gravou a auditoria de classificação.</p>
      </Card>
    )
  }
  const total = audit.total ?? 0
  return (
    <Card
      title="Classificação"
      aside={total
        ? <Badge tone="warn">{total === 1 ? '1 achado' : `${total} achados`}</Badge>
        : <Badge tone="ok">sem achados</Badge>}
    >
      {Object.entries(audit.totals ?? {}).map(([name, count]) => (
        <Row key={name} label={FINDING_LABELS[name] ?? name} value={count} />
      ))}
      {(audit.keywords ?? []).length > 0 && (
        <ul className="mt-2 space-y-1 text-[11px] text-ink-400" aria-label="Palavras-chave que puxam outra categoria">
          {(audit.keywords ?? []).map(item => (
            <li key={`${item.profile}:${item.keyword}`}>
              <span className="font-mono text-ink-200">{item.keyword}</span> em {item.profile} · {item.cards} cards
            </li>
          ))}
        </ul>
      )}
      {(audit.families ?? []).length > 0 && (
        <ul className="mt-2 space-y-1 text-[11px] text-ink-400" aria-label="Famílias fora da prateleira">
          {(audit.families ?? []).map(item => (
            <li key={item.key}>
              <span className="font-mono text-ink-200">{item.key}</span> em {item.genre}, esperado {item.expected}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-2 text-[11px] text-ink-500">
        {[audit.cards != null && `${audit.cards.toLocaleString('pt-BR')} cards auditados`, audit.generated_at && relativeTime(audit.generated_at)]
          .filter(Boolean)
          .join(' · ')}
      </p>
    </Card>
  )
}

function formatMs(value: number): string {
  return value >= 1000 ? `${(value / 1000).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} s` : `${Math.round(value)} ms`
}

function LatencyCard({ latency }: { latency: LatencyOverview }) {
  const alerting = new Set(latency.alerts.map(alert => alert.route))
  return (
    <Card
      title="Latência das rotas"
      aside={latency.alerts.length
        ? <Badge tone="bad">{latency.alerts.length === 1 ? '1 rota lenta' : `${latency.alerts.length} rotas lentas`}</Badge>
        : <Badge tone={latency.routes.length ? 'ok' : 'off'}>{latency.routes.length ? 'dentro do limite' : 'sem dados'}</Badge>}
    >
      {latency.alerts.length > 0 && (
        <ul role="alert" className="mb-3 space-y-1 rounded-lg border border-red-400/20 bg-red-400/[0.05] p-3 text-xs text-red-200">
          {latency.alerts.map(alert => (
            <li key={alert.route}>
              <span className="font-mono">{alert.route}</span>: p95 {formatMs(alert.p95_ms)}, limite {formatMs(alert.limit_ms)} ({alert.count} pedidos)
            </li>
          ))}
        </ul>
      )}
      {latency.routes.length ? (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[420px] text-left text-xs">
            <thead className="text-[10px] uppercase tracking-[0.14em] text-ink-500">
              <tr>
                <th className="py-1.5 pr-3 font-bold">Rota</th>
                <th className="py-1.5 pr-3 text-right font-bold">p50</th>
                <th className="py-1.5 pr-3 text-right font-bold">p95</th>
                <th className="py-1.5 text-right font-bold">Pedidos</th>
              </tr>
            </thead>
            <tbody>
              {latency.routes.slice(0, 12).map(row => (
                <tr key={row.route} className={`border-t border-white/5 ${alerting.has(row.route) ? 'text-red-200' : 'text-ink-300'}`}>
                  <td className="py-1.5 pr-3 font-mono">{row.route}</td>
                  <td className="py-1.5 pr-3 text-right">{formatMs(row.p50_ms)}</td>
                  <td className="py-1.5 pr-3 text-right">{formatMs(row.p95_ms)}{row.limit_ms != null ? ` / ${formatMs(row.limit_ms)}` : ''}</td>
                  <td className="py-1.5 text-right">{row.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-xs text-ink-500">Nenhum pedido /api/ desde que o backend subiu.</p>
      )}
      <p className="mt-2 text-[11px] text-ink-500">
        Últimos {latency.window} pedidos por rota, desde que o backend subiu; alerta a partir de {latency.min_samples} pedidos.
      </p>
    </Card>
  )
}

export default function OperationsOverview({ backendReady }: { backendReady: boolean }) {
  const [data, setData] = useState<OperationsOverviewResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const refresh = useCallback(async (signal?: AbortSignal) => {
    setLoading(true)
    try {
      const next = await fetchOperationsOverview(signal)
      setData(next)
      setError(null)
    } catch (err) {
      if (!signal?.aborted) setError(err instanceof Error ? err.message : String(err))
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!backendReady) return
    const controller = new AbortController()
    const cancel = deferEffect(() => refresh(controller.signal))
    return () => {
      cancel()
      controller.abort()
    }
  }, [backendReady, refresh])

  if (!backendReady) return <p className="text-sm text-ink-500">Aguardando o backend…</p>
  if (error && !data) {
    return (
      <div role="alert" className="rounded-xl border border-red-400/20 bg-red-400/[0.06] px-4 py-3 text-sm text-red-300">
        Falha ao carregar a visão geral: {error}
        <button onClick={() => void refresh()} className="ml-3 underline touch:min-h-11">tentar de novo</button>
      </div>
    )
  }
  if (!data) return <p className="text-sm text-ink-500">Carregando…</p>

  const { network, schedule, integrations, runs, queue, versions, classification, latency } = data
  const jobs = schedule.jobs
  const missingJobs = jobs.filter(job => !job.scheduled).length
  const missingIntegrations = integrations.filter(item => !item.configured).length
  const egress = network.egress ?? {}

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3 text-[11px] text-ink-500">
        <span>Atualizado {relativeTime(data.generated_at)}</span>
        <button
          onClick={() => void refresh()}
          disabled={loading}
          className="rounded px-2 py-1 font-bold uppercase touch:min-h-11 tracking-[0.14em] text-violet-300 hover:text-violet-200 disabled:opacity-40"
        >
          {loading ? 'Atualizando…' : 'Atualizar'}
        </button>
      </div>

      {versions && <VersionsCard versions={versions} />}
      {classification && <ClassificationCard audit={classification} />}
      {latency && <LatencyCard latency={latency} />}

      <div className="grid gap-4 desktop:grid-cols-2">
        <Card
          title="Rede e VPN"
          aside={network.observed
            ? <Badge tone={network.vpn_on ? 'ok' : 'warn'}>{network.vpn_on ? 'VPN ligada' : 'VPN desligada'}</Badge>
            : <Badge tone="off">sem dados</Badge>}
        >
          {network.observed ? (
            <>
              <Row label="VPN" value={network.vpn_label} />
              <Row label="IP de saída" value={egress.ip ?? '—'} />
              <Row label="Local" value={[egress.city, egress.country].filter(Boolean).join(', ') || '—'} />
              <Row label="Provedor" value={egress.organization ?? '—'} />
              <Row label="DNS" value={`${network.dns?.unbound ? 'Unbound' : 'sistema'} · ${network.dns?.resolvers.join(', ') || '—'}`} />
              <Row label="Proxy" value={[network.tor_socks && 'Tor SOCKS', network.http_proxy && 'HTTP'].filter(Boolean).join(' + ') || 'nenhum'} />
              <p className="mt-2 text-[11px] text-ink-500">
                Observado no run {network.run_kind} {relativeTime(network.observed_at)}. A VPN roda no host; o valor é o do último run.
              </p>
            </>
          ) : (
            <p className="text-xs text-ink-500">Nenhum run gravou o contexto de conexão ainda.</p>
          )}
        </Card>

        <Card
          title="Últimos runs"
          aside={queue ? <Badge tone="warn">fila: {queue.kind} {queue.status}</Badge> : <Badge tone="off">fila vazia</Badge>}
        >
          {Object.keys(runs).length ? (
            <ul>
              {Object.entries(runs).map(([kind, run]) => <RunLine key={kind} kind={kind} run={run} />)}
            </ul>
          ) : (
            <p className="text-xs text-ink-500">Nenhum run registrado em data/run-state.</p>
          )}
        </Card>
      </div>

      <Card
        title="Agendamentos"
        aside={schedule.available
          ? <span className="text-[11px] text-ink-500">{schedule.timezone} · {jobs.length - missingJobs} de {jobs.length} agendados</span>
          : <Badge tone="bad">cron não encontrado</Badge>}
      >
        {schedule.available ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead className="text-[10px] uppercase tracking-[0.14em] text-ink-500">
                <tr>
                  <th className="py-2 pr-3 font-bold">Job</th>
                  <th className="py-2 pr-3 font-bold">Quando</th>
                  <th className="py-2 pr-3 font-bold">Próxima</th>
                  <th className="py-2 pr-3 font-bold">Última atividade</th>
                  <th className="py-2 font-bold">Estado</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map(job => (
                  <tr key={job.id} className={`border-t border-white/5 ${job.scheduled ? '' : 'bg-amber-400/[0.03]'}`}>
                    <td className="py-2 pr-3">
                      <div className="font-bold text-ink-100">{job.label}</div>
                      <div className="text-[11px] text-ink-500">{job.description}</div>
                    </td>
                    <td className="py-2 pr-3 text-ink-300" title={job.cron}>{job.when ?? '—'}</td>
                    <td className="py-2 pr-3 text-ink-300">{job.scheduled ? relativeTime(job.next_run) : '—'}</td>
                    <td className="py-2 pr-3 text-ink-300">{relativeTime(job.last_run?.finished_at ?? job.last_activity)}</td>
                    <td className="py-2">
                      {job.scheduled
                        ? <Badge tone={job.last_run ? runTone(job.last_run.status) : 'ok'}>{job.last_run?.status ?? 'agendado'}</Badge>
                        : <Badge tone="warn">não agendado</Badge>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-xs text-ink-500">deploy/docker/streamworks.cron não existe neste backend.</p>
        )}
      </Card>

      <Card
        title="Integrações"
        aside={<span className="text-[11px] text-ink-500">{integrations.length - missingIntegrations} de {integrations.length} configuradas</span>}
      >
        <ul className="grid gap-2 sm:grid-cols-2 desktop:grid-cols-3">
          {integrations.map(item => (
            <li key={item.id} className={`rounded-lg border p-3 ${item.configured ? 'border-emerald-400/15 bg-emerald-400/[0.03]' : 'border-amber-400/15 bg-amber-400/[0.03]'}`}>
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-bold text-ink-100">{item.label}</span>
                <Badge tone={item.configured ? 'ok' : 'warn'}>{item.configured ? 'ok' : 'falta'}</Badge>
              </div>
              <p className="mt-1 text-[11px] text-ink-500">{item.description}</p>
              {!item.configured && (
                <p className="mt-1 font-mono text-[10px] text-amber-300/80">{item.missing.join(', ')} no .env</p>
              )}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  )
}
