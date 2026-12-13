import { AlertTriangle } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { RunHistoryConnection, RunHistoryEntry } from '@/types'
import { activateRun, fetchRunHistory } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'

interface Props {
  backendReady: boolean
  onPlaylistUpdated?: () => void
}

function number(value: number | null | undefined): string {
  return (value ?? 0).toLocaleString('pt-BR')
}

function percentage(value: number | null | undefined, digits: number): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? `${value.toFixed(digits)}%`
    : '—'
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return value
  return new Date(timestamp).toLocaleString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function kindLabel(entry: RunHistoryEntry): string {
  if (entry.kind === 'full') return 'Full-validation'
  if (entry.kind === 'daily') return 'Pipeline diário'
  if (entry.kind === 'vod') return 'Pipeline VOD'
  return entry.kind
}

/** PIPE-04: daily, full e VOD dividem um lock; o pulo diz por quê. */
const REASON_LABELS: Record<string, string> = {
  lock_busy: 'outro job pesado em execução',
  lock_timeout: 'esperou o lock e desistiu',
  // AUD-42: motivos que o reconcile e os traps gravam no run-state.
  orphaned_after_restart: 'sem conclusão após reinício dos contêineres',
  signal_TERM: 'encerrado por sinal (TERM)',
}

function reasonLabel(reason: string | null | undefined): string {
  if (!reason) return '—'
  return REASON_LABELS[reason] ?? reason
}

function waitedLabel(seconds: number | null | undefined): string {
  if (seconds == null) return '—'
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.round(seconds / 60)
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)}h${String(minutes % 60).padStart(2, '0')}`
}

/** AUD-42: texto da nota quando o backend recusa ativação sem explicar. */
const DEFAULT_ACTIVATE_HINT = 'A ativação de runs é feita na máquina de cálculo.'

/** Status cujo `reason` aparece no cabeçalho do run, não só no detalhe. */
const HEADER_REASON_STATUSES = new Set(['skipped', 'interrupted'])

type Tone = 'emerald' | 'red' | 'sky' | 'amber' | 'ink'

function statusTone(entry: RunHistoryEntry): Tone {
  if (entry.status === 'running' && entry.lock_wait) return 'amber'
  if (entry.status === 'running') return 'sky'
  if (entry.status === 'completed' || entry.status === 'ok') return 'emerald'
  if (entry.status === 'failed') return 'red'
  if (entry.status === 'skipped' || entry.status === 'interrupted') return 'amber'
  return 'ink'
}

const TONE_CLASS: Record<Tone, string> = {
  emerald: 'border-emerald-400/20 bg-emerald-400/10 text-emerald-300',
  red: 'border-red-400/20 bg-red-400/10 text-red-300',
  sky: 'border-sky-400/20 bg-sky-400/10 text-sky-300',
  amber: 'border-amber-400/20 bg-amber-400/10 text-amber-300',
  ink: 'border-white/10 bg-white/5 text-ink-400',
}

function StatusPill({ entry }: { entry: RunHistoryEntry }) {
  const tone = statusTone(entry)
  const label = entry.status === 'completed' || entry.status === 'ok'
    ? 'concluído'
    : entry.status === 'failed'
    ? 'falhou'
    : entry.status === 'running' && entry.lock_wait
    ? 'aguardando lock'
    : entry.status === 'running'
    ? 'em execução'
    : entry.status === 'skipped'
    ? 'ignorado'
    : entry.status === 'interrupted'
    ? 'interrompido'
    : entry.status
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10px] font-black uppercase tracking-wider ${TONE_CLASS[tone]}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${tone === 'ink' ? 'bg-ink-400' : `bg-current`}`} />
      {label}
    </span>
  )
}

function Stat({ value, label, accent }: { value: string; label: string; accent?: string }) {
  return (
    <div className="min-w-[64px]">
      <div className={`text-sm font-black tabular-nums leading-none ${accent ?? 'text-ink-100'}`}>{value}</div>
      <div className="mt-1 text-[9px] font-bold uppercase tracking-wider text-ink-500">{label}</div>
    </div>
  )
}

/** Aba "Playlists e Histórico" — lista full-validations e pipelines diários
 * recentes com seus resultados (válidos/inválidos), o veredito do quality gate
 * (SLO de falhas transitórias) e permite publicar manualmente runs aprovados
 * que ainda tenham snapshot íntegro em disco, sem precisar revalidar. */
export default function RunHistoryPanel({ backendReady, onPlaylistUpdated }: Props) {
  const [runs, setRuns] = useState<RunHistoryEntry[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [expanded, setExpanded] = useState<string | null>(null)
  const [activating, setActivating] = useState<string | null>(null)
  const [activateError, setActivateError] = useState<string | null>(null)
  // AUD-42: no host de publicação o backend responde `can_activate: false`;
  // backend antigo não manda o campo e continua permitindo ativar.
  const [activation, setActivation] = useState<{ enabled: boolean; hint: string }>({
    enabled: true,
    hint: DEFAULT_ACTIVATE_HINT,
  })

  const refresh = useCallback(async () => {
    if (!backendReady) return
    try {
      const response = await fetchRunHistory(30)
      setRuns(response.runs)
      setActivation({
        enabled: response.can_activate !== false,
        hint: response.activate_hint || DEFAULT_ACTIVATE_HINT,
      })
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao consultar o histórico')
    }
  }, [backendReady])

  useEffect(() => deferEffect(refresh), [refresh])

  const handleActivate = useCallback(async (runId: string) => {
    if (activating) return
    const confirmed = window.confirm(
      'Publicar esta execução agora?\n\nA playlist funcional exibida no app será trocada imediatamente pela deste run (após reconferência de integridade). O snapshot atualmente ativo continua salvo e pode ser restaurado depois.'
    )
    if (!confirmed) return
    setActivating(runId)
    setActivateError(null)
    try {
      const result = await activateRun(runId)
      if (!result.ok) {
        setActivateError(result.error || 'Não foi possível publicar este run')
        return
      }
      await refresh()
      onPlaylistUpdated?.()
    } catch (err) {
      setActivateError(err instanceof Error ? err.message : 'Falha ao publicar o run selecionado')
    } finally {
      setActivating(null)
    }
  }, [activating, onPlaylistUpdated, refresh])

  if (error) {
    return (
      <div className="rounded-xl border border-red-400/20 bg-red-400/5 p-4 text-sm text-red-200" role="alert">
        {error}
      </div>
    )
  }

  if (!runs) {
    return (
      <div className="space-y-2" aria-label="Carregando histórico de runs">
        {[0, 1, 2].map(i => (
          <div key={i} className="h-16 animate-pulse rounded-xl border border-white/[0.07] bg-white/[0.02]" />
        ))}
      </div>
    )
  }

  const activationNote = activation.enabled ? null : (
    <p className="rounded-xl border border-white/[0.08] bg-white/[0.02] px-3 py-2 text-[11px] text-ink-400">
      {activation.hint}
    </p>
  )

  if (runs.length === 0) {
    return (
      <div className="flex flex-col gap-3">
        {activationNote}
        <p className="text-sm text-ink-500">
          Nenhuma execução registrada ainda. Rode um pipeline ou uma full-validation na aba Pipeline.
        </p>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-3" aria-label="Histórico de playlists e execuções">
      {activateError && (
        <div role="alert" className="rounded-xl border border-red-400/25 bg-red-400/10 px-3 py-2 text-xs text-red-200">
          {activateError}
        </div>
      )}
      {activationNote}
      <ul className="flex flex-col gap-2">
        {runs.map(entry => {
          const isOpen = expanded === entry.run_id
          const gateFailed = entry.quality?.ok === false
          const qualityErrors = entry.quality?.errors ?? []
          const canActivate = activation.enabled && entry.has_snapshot && !entry.is_active && !gateFailed
          return (
            <li
              key={entry.run_id}
              className={`overflow-hidden rounded-xl border transition ${
                entry.is_active
                  ? 'border-emerald-400/25 bg-emerald-400/[0.04]'
                  : 'border-white/[0.08] bg-white/[0.02]'
              }`}
            >
              <button
                type="button"
                onClick={() => setExpanded(isOpen ? null : entry.run_id)}
                className="flex w-full flex-col gap-3 px-4 py-3 text-left sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    {entry.is_active && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-400/30 bg-emerald-400/15 px-2 py-0.5 text-[9px] font-black uppercase tracking-wider text-emerald-200">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" aria-hidden="true" /> no ar agora
                      </span>
                    )}
                    <span className="text-sm font-bold text-white">{kindLabel(entry)}</span>
                    <span className="rounded-full border border-white/10 bg-black/20 px-2 py-0.5 text-[10px] font-bold text-ink-400">
                      {entry.preset}
                    </span>
                    <StatusPill entry={entry} />
                    {gateFailed && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-amber-400/25 bg-amber-400/10 px-2 py-0.5 text-[9px] font-black uppercase tracking-wider text-amber-300">
                        <AlertTriangle size={10} aria-hidden="true" /> SLO reprovado
                      </span>
                    )}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-ink-500">
                    <span className="font-mono">{entry.run_id.slice(0, 12)}…</span>
                    <span>·</span>
                    <span>{formatDateTime(entry.started_at)}</span>
                    {entry.duration && (
                      <>
                        <span>·</span>
                        <span>{entry.duration}</span>
                      </>
                    )}
                    {entry.status === 'running' && entry.lock_wait && (
                      <>
                        <span>·</span>
                        <span className="text-amber-300/90">
                          lock com {entry.lock_wait.holder ?? 'outro job'}
                        </span>
                      </>
                    )}
                    {HEADER_REASON_STATUSES.has(entry.status) && entry.reason && (
                      <>
                        <span>·</span>
                        <span className="text-amber-300/90">{reasonLabel(entry.reason)}</span>
                      </>
                    )}
                  </div>
                </div>

                {entry.results && (
                  <div className="flex items-center gap-4 overflow-x-auto pl-0 sm:pl-4">
                    <Stat value={number(entry.results.valid)} label="válidos" accent="text-emerald-300" />
                    <Stat value={number(entry.results.invalid)} label="inválidos" accent="text-red-300/90" />
                    <Stat value={number(entry.results.published)} label="publicados" />
                    {entry.quality && (
                      <Stat
                        value={percentage(entry.quality.transient_pct, 1)}
                        label="transitórios"
                        accent={gateFailed ? 'text-amber-300' : 'text-ink-300'}
                      />
                    )}
                  </div>
                )}
              </button>

              {isOpen && (
                <div className="border-t border-white/[0.06] bg-black/15 px-4 py-3">
                  <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                    <Detail label="Início" value={formatDateTime(entry.started_at)} />
                    <Detail label="Fim" value={formatDateTime(entry.finished_at)} />
                    <Detail label="Exit code" value={entry.exit_code == null ? '—' : String(entry.exit_code)} />
                    <Detail label="Total testado" value={entry.results ? number(entry.results.total) : '—'} />
                    <Detail label="Cache hits" value={entry.results ? number(entry.results.cache_hits) : '—'} />
                    <Detail
                      label="Teto do SLO"
                      value={percentage(entry.quality?.gate_max_transient_pct, 0)}
                    />
                    <Detail label="Modo do gate" value={entry.quality?.gate_mode ?? '—'} />
                    <Detail label="Snapshot em disco" value={entry.has_snapshot ? 'sim' : 'não'} />
                    <Detail label="Espera do lock" value={waitedLabel(entry.lock_waited_s)} />
                    <Detail label="Motivo" value={reasonLabel(entry.reason)} />
                  </div>

                  {qualityErrors.length > 0 && (
                    <div className="mt-3">
                      <div className="text-[10px] font-black uppercase tracking-wider text-amber-300">
                        Avisos / falhas do quality gate
                      </div>
                      <ul className="mt-1.5 space-y-1">
                        {qualityErrors.map((message, i) => (
                          <li key={i} className="text-xs text-ink-400">• {message}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {entry.connection && <ConnectionBlock connection={entry.connection} />}

                  {(entry.is_active || activation.enabled) && (
                    <div className="mt-3 flex items-center gap-2">
                      {entry.is_active ? (
                        <span className="text-[11px] font-bold text-emerald-300">
                          Esta é a playlist publicada atualmente para o frontend.
                        </span>
                      ) : canActivate ? (
                        <button
                          type="button"
                          onClick={() => void handleActivate(entry.run_id)}
                          disabled={activating !== null}
                          className="inline-flex min-h-9 items-center gap-1.5 rounded-full border border-violet-400/25 bg-violet-400/10 px-3 py-1.5 text-[10px] font-black uppercase tracking-wider text-violet-200 transition hover:bg-violet-400/20 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {activating === entry.run_id ? (
                            <>
                              <span className="h-2 w-2 animate-spin rounded-full border border-violet-300 border-t-transparent" />
                              Publicando…
                            </>
                          ) : (
                            'Usar esta playlist no frontend'
                          )}
                        </button>
                      ) : gateFailed ? (
                        <span className="text-[11px] text-amber-300">
                          Quality gate reprovado — publicação bloqueada.
                        </span>
                      ) : (
                        <span className="text-[11px] text-ink-500">
                          Sem snapshot em disco — não pode ser publicada sem revalidar.
                        </span>
                      )}
                    </div>
                  )}
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-[9px] font-bold uppercase tracking-wider text-ink-500">{label}</div>
      <div className="mt-0.5 truncate font-semibold text-ink-200" title={value}>{value}</div>
    </div>
  )
}

function vpnLabel(connection: RunHistoryConnection): string {
  const vpn = connection.vpn ?? {}
  const egress = connection.egress ?? {}
  if (vpn.active || egress.mullvad_exit_ip) {
    const client = (vpn.client ?? 'túnel').replace(/_/g, ' ')
    return `ON · ${client}`
  }
  if (vpn.client) return 'desligada · egress direto'
  return 'sem túnel detectado'
}

function ConnectionBlock({ connection }: { connection: RunHistoryConnection }) {
  const egress = connection.egress ?? {}
  const vpn = connection.vpn ?? {}
  const dns = connection.dns ?? {}
  const proxy = connection.proxy ?? {}
  const location = [egress.city, egress.country].filter(Boolean).join(' / ')
  const org = egress.organization ?? egress.asn_organization
  return (
    <div className="mt-3">
      <div className="text-[10px] font-black uppercase tracking-wider text-violet-300">
        Conexão do run
      </div>
      <div className="mt-1.5 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
        <Detail
          label="VPN"
          value={`${vpnLabel(connection)}${vpn.client_status ? ` · ${vpn.client_status.slice(0, 48)}` : ''}`}
        />
        <Detail label="Egress" value={[egress.ip, location].filter(Boolean).join(' · ') || '—'} />
        <Detail label="Provedor / org" value={org ?? '—'} />
        <Detail label="Rede / interface" value={vpn.default_interface ?? connection.hostname ?? '—'} />
        <Detail label="DNS" value={(dns.resolv_conf ?? []).join(', ') || '—'} />
        <Detail label="Unbound" value={dns.unbound == null ? '—' : dns.unbound ? 'respondendo' : 'sem resposta'} />
        <Detail label="Proxy" value={proxy.all_proxy ?? proxy.http_proxy ?? (proxy.tor_socks ? 'SOCKS/Tor' : 'direto')} />
        <Detail label="Coletado em" value={formatDateTime(connection.collected_at)} />
      </div>
    </div>
  )
}
