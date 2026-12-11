import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchRemoteStatus } from '@/api/client'
import type { BackendStateResponse, RemoteJobStatus, RemoteStatusResponse } from '@/types'
import { deferEffect } from '@/lib/deferEffect'

const POLL_INTERVAL_MS = 30_000

function number(value: number | undefined): string {
  return (value ?? 0).toLocaleString('pt-BR')
}

function relativeTime(value: string | undefined): string {
  if (!value) return 'sem atualização'
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return value
  const seconds = Math.max(0, Math.round((Date.now() - timestamp) / 1000))
  if (seconds < 60) return `há ${seconds}s`
  if (seconds < 3600) return `há ${Math.floor(seconds / 60)}min`
  return `há ${Math.floor(seconds / 3600)}h`
}

function jobLabel(job: RemoteJobStatus): string {
  if (job.kind === 'full-validation') return 'Full-validation exaustiva'
  if (job.kind === 'daily') return 'Pipeline diário'
  return job.kind
}

export default function RemoteStatusPanel({ backendReady, backendState }: {
  backendReady: boolean
  backendState: BackendStateResponse | null
}) {
  const [status, setStatus] = useState<RemoteStatusResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [stale, setStale] = useState(false)
  const remoteDisabledRef = useRef(false)

  const refresh = useCallback(async () => {
    if (!backendReady) return
    try {
      const next = await fetchRemoteStatus()
      remoteDisabledRef.current = next.configured === false
      setStatus(next)
      // Idade calculada na resposta, não no render (react-hooks/purity): o
      // polling refaz a conta a cada POLL_INTERVAL_MS.
      setStale(Boolean(next.generated_at) && Date.now() - Date.parse(next.generated_at ?? '') > 150_000)
    } catch (error) {
      setStatus({
        ok: false,
        configured: true,
        error: error instanceof Error ? error.message : 'Falha ao consultar o servidor remoto',
      })
    } finally {
      setLoading(false)
    }
  }, [backendReady])

  useEffect(() => {
    if (!backendReady) return
    const cancel = deferEffect(refresh)
    const timer = window.setInterval(() => {
      if (!remoteDisabledRef.current) void refresh()
    }, POLL_INTERVAL_MS)
    return () => {
      cancel()
      window.clearInterval(timer)
    }
  }, [backendReady, refresh])

  // Sem backend não há o que detectar: o esqueleto só aparece com consulta
  // em andamento (antes um setLoading(false) síncrono no efeito fazia isso).
  if (loading && backendReady) {
    return (
      <section className="mb-5 animate-pulse rounded-2xl border border-sky-400/10 bg-sky-400/[0.035] p-5" aria-label="Detectando backend ativo">
        <div className="h-4 w-40 rounded bg-white/10" />
        <div className="mt-4 h-16 rounded-xl bg-white/[0.04]" />
      </section>
    )
  }

  if (status?.configured === false) {
    const docker = backendState?.backend_mode === 'docker-local'
    return (
      <section className="mb-5 rounded-2xl border border-emerald-400/20 bg-emerald-400/[0.05] p-5" aria-label="Backend local ativo">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex items-center gap-2 text-[10px] font-black uppercase tracking-[0.2em] text-emerald-300">
              <span className="h-2 w-2 rounded-full bg-emerald-300" />
              Backend detectado automaticamente
            </div>
            <h2 className="mt-1.5 text-xl font-black text-white">
              {docker ? 'Docker local' : 'Processo local'}
            </h2>
            <p className="mt-1 text-sm text-ink-400">
              Operações conectadas ao serviço em 127.0.0.1:8472. Nenhum backend remoto configurado.
            </p>
          </div>
          <span className="w-fit rounded-full border border-emerald-400/20 bg-emerald-400/10 px-3 py-1 text-[10px] font-black uppercase tracking-wider text-emerald-200">
            {backendReady ? 'Ativo' : 'Iniciando'}
          </span>
        </div>
      </section>
    )
  }

  if (!status?.ok) {
    return (
      <section className="mb-5 rounded-2xl border border-amber-400/20 bg-amber-400/[0.05] p-5" aria-label="Status remoto indisponível">
        <div className="flex items-center justify-between gap-3">
          <div>
            <div className="text-[10px] font-black uppercase tracking-[0.2em] text-amber-300">Servidor remoto</div>
            <h2 className="mt-1 text-lg font-black text-white">Status remoto indisponível</h2>
          </div>
          <button type="button" onClick={() => void refresh()} className="btn-ghost text-xs">Tentar novamente</button>
        </div>
        <p className="mt-2 text-sm text-ink-400">{status?.error || 'Aguardando a configuração da playlist remota.'}</p>
      </section>
    )
  }

  const job = status.active_job
  const progress = job?.progress
  const tone = stale ? 'amber' : job?.status === 'running' ? 'sky' : 'emerald'
  const toneClass = {
    amber: 'border-amber-400/25 bg-amber-400/[0.055]',
    sky: 'border-sky-400/25 bg-sky-400/[0.055]',
    emerald: 'border-emerald-400/25 bg-emerald-400/[0.055]',
  }[tone]
  const dotClass = {
    amber: 'bg-amber-300',
    sky: 'bg-sky-300',
    emerald: 'bg-emerald-300',
  }[tone]

  return (
    <section className={`mb-5 rounded-2xl border p-5 ${toneClass}`} aria-label="Status do servidor remoto">
      <div className="flex flex-col gap-4 desktop:flex-row desktop:items-start desktop:justify-between">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-black uppercase tracking-[0.2em] text-sky-200">
            <span className={`h-2 w-2 rounded-full ${dotClass}`} />
            Servidor remoto · {status.host || 'streamworks'}
          </div>
          <h2 className="mt-1.5 text-xl font-black text-white">
            {job ? jobLabel(job) : 'Servidor pronto'}
          </h2>
          <p className="mt-1 text-xs text-ink-400">
            {job?.status === 'running'
              ? `Preset ${job.preset || 'overnight'} · iniciado ${relativeTime(job.started_at || undefined)}`
              : `Última leitura ${relativeTime(status.generated_at)}`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-[10px] font-bold uppercase tracking-wider">
          <span className="rounded-full border border-white/10 bg-black/20 px-2.5 py-1 text-ink-300">
            Disco {status.system?.disk_percent ?? 0}%
          </span>
          <span className="rounded-full border border-white/10 bg-black/20 px-2.5 py-1 text-ink-300">
            Atualizado {relativeTime(status.generated_at)}
          </span>
          {status.telegram && status.telegram.status !== 'ok' && (
            <span
              role="status"
              className={
                status.telegram.status === 'outage'
                  ? 'rounded-full border border-rose-400/30 bg-rose-500/10 px-2.5 py-1 text-rose-200'
                  : 'rounded-full border border-amber-400/30 bg-amber-500/10 px-2.5 py-1 text-amber-200'
              }
            >
              Telegram {status.telegram.status === 'outage' ? 'indisponível' : 'instável'}
              {status.telegram.consecutive_failures
                ? ` · ${status.telegram.consecutive_failures} falhas`
                : ''}
              {status.telegram.outage_since ? ` desde ${relativeTime(status.telegram.outage_since)}` : ''}
            </span>
          )}
        </div>
      </div>

      {progress && (
        <div className="mt-5">
          <div className="mb-2 flex items-end justify-between gap-3">
            <div>
              <span className="text-2xl font-black tabular-nums text-white">{progress.percent.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%</span>
              <span className="ml-2 text-xs text-ink-500">{number(progress.completed)} / {number(progress.total)}</span>
            </div>
            <div className="text-right text-xs tabular-nums text-ink-400">
              <span className="text-emerald-300">{number(progress.valid)} válidas</span>
              <span className="mx-2 text-ink-500">·</span>
              <span>{number(progress.invalid)} inválidas</span>
            </div>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-black/30">
            <div
              className="h-full rounded-full bg-gradient-to-r from-violet-500 via-sky-400 to-emerald-400 transition-[width] duration-700"
              style={{ width: `${Math.min(100, Math.max(0, progress.percent))}%` }}
            />
          </div>
        </div>
      )}

      <div className="mt-5 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Metric label="Playlist publicada" value={number(status.catalog?.functional)} />
        <Metric label="Catálogo normalizado" value={number(status.catalog?.normalized)} />
        <Metric label="Cache processado" value={number(status.cache?.entries)} />
        <Metric
          label="Último pipeline"
          value={status.last_pipeline?.status === 'ok' ? 'OK' : status.last_pipeline?.status || '—'}
          hint={status.last_pipeline?.duration || undefined}
        />
      </div>
    </section>
  )
}

function Metric({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-white/[0.07] bg-black/15 px-3 py-2.5">
      <div className="text-[9px] font-bold uppercase tracking-wider text-ink-500">{label}</div>
      <div className="mt-1 text-base font-black tabular-nums text-ink-100">{value}</div>
      {hint && <div className="text-[10px] text-ink-500">{hint}</div>}
    </div>
  )
}
