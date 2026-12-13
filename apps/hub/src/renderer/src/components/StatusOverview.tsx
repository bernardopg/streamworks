import { ArrowUpRight, Ban, Check, RotateCw, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { BackendStateResponse, Category, ValidationPreset } from '@/types'
import { apiBase, fetchValidationPresets } from '@/api/client'
import { usePlaylistRefresh } from '@/hooks/usePlaylistRefresh'
import { formatDuration } from '@/lib/format'
import OperationsOverview from './OperationsOverview'
import StatsPanel from './StatsPanel'
import PipelinePanel from './PipelinePanel'
import KodiPanel from './KodiPanel'
import RunInsightsPanel from './RunInsightsPanel'
import RunHistoryPanel from './RunHistoryPanel'

import { OPERATIONS_TABS, OPERATIONS_TAB_LABELS, routeHash } from '@/lib/routes'
import type { OperationsTab } from '@/lib/routes'

export type { OperationsTab }

interface Props {
  categories: Category[]
  backendState: BackendStateResponse | null
  backendReady: boolean
  mpvAvailable: boolean
  activeCategory?: string
  onPlaylistUpdated?: () => void
  tab: OperationsTab
  onTabChange: (tab: OperationsTab) => void
}

function formatCount(value: number): string {
  return new Intl.NumberFormat('pt-BR', { notation: value > 9999 ? 'compact' : 'standard', maximumFractionDigits: 1 }).format(value)
}

function formatAge(seconds: number): { label: string; stale: boolean; critical: boolean } {
  if (seconds < 0) return { label: '—', stale: false, critical: false }
  const h = seconds / 3600
  if (h < 1) return { label: `${Math.round(seconds / 60)}min atrás`, stale: false, critical: false }
  if (h < 24) return { label: `${Math.floor(h)}h atrás`, stale: h > 12, critical: false }
  const d = Math.floor(h / 24)
  return { label: `${d}d atrás`, stale: true, critical: h > 72 }
}

function Pill({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className={`inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-[10px] font-black uppercase tracking-[0.16em] ${
      ok
        ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-300'
        : 'border-amber-400/20 bg-amber-400/10 text-amber-300'
    }`}>
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? 'bg-emerald-300' : 'bg-amber-300'}`} />
      {label}
    </span>
  )
}

function Metric({ value, label }: { value: string; label: string }) {
  return (
    <div className="shrink-0 border-l border-white/10 pl-4 first:border-l-0 first:pl-0">
      <div className="whitespace-nowrap text-lg font-black leading-none text-white tabular-nums">{value}</div>
      <div className="mt-1 text-[10px] font-bold uppercase tracking-[0.18em] text-ink-500">{label}</div>
    </div>
  )
}

const FALLBACK_PRESETS: ValidationPreset[] = [
  { id: 'fast', label: 'Rápido', hint: '64w · 5s', workers: 64, timeout: 5 },
  { id: 'moderate', label: 'Moderado', hint: '32w · 15s', workers: 32, timeout: 15 },
  { id: 'thorough', label: 'Completo', hint: '16w · 30s', workers: 16, timeout: 30 },
]

function PresetCard({ preset, selected, onSelect }: { preset: ValidationPreset; selected: boolean; onSelect: () => void }) {
  const bench = preset.benchmark
  const measured = preset.estimate_basis === 'benchmark'
  return (
    <button
      onClick={onSelect}
      aria-pressed={selected}
      className={`flex flex-col gap-2 rounded-xl border p-3 text-left transition focus:outline-none focus:ring-2 focus:ring-violet-500/40 ${
        selected
          ? 'border-violet-400/50 bg-violet-400/10'
          : 'border-white/10 bg-white/[0.02] hover:border-white/20'
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-black text-white">{preset.label}</span>
        <span className="font-mono text-[10px] text-ink-500">{preset.workers} workers · {preset.timeout}s</span>
      </div>
      {preset.description && <p className="text-[11px] leading-5 text-ink-400">{preset.description}</p>}
      <div className="mt-auto flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-white/5 pt-2 text-[11px]">
        {preset.estimate_seconds != null ? (
          <span className={measured ? 'font-bold text-emerald-300' : 'text-amber-300'} title={measured ? 'Mediana medida' : `Extrapolado de ${preset.estimate_basis}`}>
            {measured ? '' : '≈ '}{formatDuration(preset.estimate_seconds)} validando
          </span>
        ) : (
          <span className="text-ink-500">sem estimativa</span>
        )}
        {bench ? (
          <span className="text-ink-500">
            {bench.runs} {bench.runs === 1 ? 'run' : 'runs'}
            {bench.valid != null && ` · ${Math.round(bench.valid).toLocaleString('pt-BR')} válidos`}
            {bench.success_rate != null && ` (${bench.success_rate.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%)`}
            {bench.total_seconds != null && ` · pipeline ${formatDuration(bench.total_seconds)}`}
          </span>
        ) : (
          <span className="text-ink-500">sem benchmark</span>
        )}
      </div>
    </button>
  )
}

export default function StatusOverview({ categories, backendState, backendReady, mpvAvailable, activeCategory, onPlaylistUpdated, tab: activeTab, onTabChange }: Props) {
  const totalChannels = categories.find(cat => cat.slug === 'todos')?.count
    ?? categories.reduce((sum, cat) => sum + (cat.slug === 'destaque' ? 0 : cat.count), 0)
  const active = categories.find(cat => cat.slug === activeCategory)
  const mpvRunning = Boolean(backendState?.mpv?.running)
  const hlsProxy = Boolean(backendState?.hls_proxy)

  const [showLog, setShowLog] = useState(false)
  const [preset, setPreset] = useState('fast')
  const [presets, setPresets] = useState<ValidationPreset[]>(FALLBACK_PRESETS)

  const { status, validateStatus, isRefreshing, startRefresh, cancelRefresh } = usePlaylistRefresh(onPlaylistUpdated)

  useEffect(() => {
    if (!backendReady) return
    let cancelled = false

    fetchValidationPresets()
      .then(response => {
        if (cancelled || !response.ok || response.presets.length === 0) return
        const options = response.presets
        setPresets(options)
        setPreset(current => options.some(option => option.id === current)
          ? current
          : options.find(option => option.id === response.default)?.id || options[0].id)
      })
      .catch(() => {
        /* backend may still be warming up */
      })

    return () => {
      cancelled = true
    }
  }, [backendReady])

  // Falha nova abre o log; ajuste no render quando o exit code muda.
  const exitcode = validateStatus?.exitcode
  const [previousExitcode, setPreviousExitcode] = useState(exitcode)
  if (previousExitcode !== exitcode) {
    setPreviousExitcode(exitcode)
    if (exitcode != null && exitcode !== 0) setShowLog(true)
  }

  const age = status ? formatAge(status.age_seconds) : { label: '…', stale: false, critical: false }

  const lastLines = validateStatus?.log.slice(-6) ?? []

  return (
    <section className="overflow-hidden rounded-2xl border border-white/10 bg-[#0A0A14]/88 shadow-card backdrop-blur-2xl" aria-label="Status e ferramentas do backend">
      {/* Top bar: pills + metrics */}
      <div className="flex flex-col gap-4 p-4 sm:p-5 desktop:flex-row desktop:items-center desktop:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <Pill ok={backendReady} label={backendReady ? 'backend ativo' : 'backend iniciando'} />
          <Pill ok={hlsProxy} label={hlsProxy ? 'proxy pronto' : 'proxy aguardando'} />
          <Pill ok={mpvAvailable} label={mpvAvailable ? 'mpv disponível' : 'mpv não detectado'} />
          {mpvRunning && backendState?.mpv?.title && (
            <span className="min-w-0 truncate rounded-full border border-emerald-400/20 bg-emerald-400/10 px-2.5 py-1 text-xs font-semibold text-emerald-200">
              No mpv: {backendState.mpv.title}
            </span>
          )}
          <span className={`inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-[10px] font-black uppercase tracking-[0.16em] ${
            age.critical ? 'border-red-400/30 bg-red-400/10 text-red-300'
            : age.stale ? 'border-amber-400/20 bg-amber-400/10 text-amber-300'
            : 'border-emerald-400/20 bg-emerald-400/10 text-emerald-300'
          }`}>
            <span className={`h-1.5 w-1.5 rounded-full ${age.critical ? 'bg-red-400' : age.stale ? 'bg-amber-300' : 'bg-emerald-300'}`} />
            Lista: {age.label}
          </span>
        </div>

        {/* Quebra linha em vez de rolar: com a barra de rolagem escondida, o botão
            Dashboard ficava cortado na borda em telas de celular. */}
        <div className="flex flex-wrap items-center gap-4">
          <Metric value={formatCount(totalChannels)} label="canais" />
          <Metric value={formatCount(categories.length)} label="categorias" />
          {active && <Metric value={formatCount(active.count)} label="na seção" />}
          <a
            href={`${apiBase()}/`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-11 shrink-0 items-center justify-center gap-1 whitespace-nowrap rounded-xl border border-violet-400/20 bg-violet-400/10 px-3 py-2 text-xs font-black uppercase tracking-[0.16em] text-violet-200 transition hover:border-violet-300/40 hover:bg-violet-400/15 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            title={backendState?.dashboard ? `Dashboard: ${backendState.dashboard}` : 'Abrir dashboard Python'}
          >
            Dashboard <ArrowUpRight size={13} aria-hidden="true" />
          </a>
        </div>
      </div>

      {/* Tab bar */}
      <nav
        aria-label="Seções de Operações"
        className="flex snap-x items-center gap-1 overflow-x-auto border-t border-white/8 px-4 pt-2 [mask-image:linear-gradient(to_right,black_85%,transparent)] [scrollbar-width:none] sm:px-5 desktop:[mask-image:none] [&::-webkit-scrollbar]:hidden"
      >
        {OPERATIONS_TABS.map(tab => (
          <a
            key={tab}
            href={routeHash('__operations__', tab)}
            onClick={event => {
              if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return
              event.preventDefault()
              onTabChange(tab)
            }}
            aria-current={activeTab === tab ? 'page' : undefined}
            className={`inline-flex min-h-11 shrink-0 snap-start items-center whitespace-nowrap px-4 py-2 text-[11px] font-bold uppercase tracking-wider transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/40 ${
              activeTab === tab
                ? 'border-b-2 border-violet-400 text-violet-200'
                : 'text-ink-500 hover:text-ink-300'
            }`}
          >
            {OPERATIONS_TAB_LABELS[tab]}
          </a>
        ))}
      </nav>

      {/* Tab content */}
      <div className="p-4 pt-3 sm:p-5 sm:pt-4">
        {/* ── Validar tab ── */}
        {activeTab === 'validate' && (
          <div className="flex flex-col gap-3">
            <p className="text-xs leading-5 text-ink-500">
              Revalida a lista atual com o preset escolhido. Tempos em verde são a mediana medida nos runs do pipeline;
              em amarelo, extrapolação a partir do preset com mais runs.
            </p>
            {!isRefreshing && (
              <div className="grid gap-2 sm:grid-cols-2 desktop:grid-cols-3">
                {presets.map(p => (
                  <PresetCard key={p.id} preset={p} selected={preset === p.id} onSelect={() => setPreset(p.id)} />
                ))}
              </div>
            )}
            <div className="flex flex-wrap items-center gap-2">

              <button
                onClick={() => void startRefresh(preset)}
                disabled={isRefreshing || !backendReady}
                className={`inline-flex min-h-11 items-center gap-1.5 rounded-full border px-4 py-2 text-[10px] font-black uppercase tracking-[0.16em] transition ${
                  isRefreshing
                    ? 'cursor-not-allowed border-violet-400/20 bg-violet-400/10 text-violet-400'
                    : 'border-violet-400/25 bg-violet-400/10 text-violet-200 hover:bg-violet-400/20 disabled:opacity-40 disabled:cursor-not-allowed'
                }`}
                title={backendReady ? `Executar validação (${preset})` : 'Aguardando backend'}
              >
                {isRefreshing ? (
                  <>
                    <span className="h-2 w-2 rounded-full border border-violet-400 border-t-transparent animate-spin" />
                    Validando…
                  </>
                ) : (
                  <><RotateCw size={12} aria-hidden="true" /> Validar com {presets.find(p => p.id === preset)?.label ?? preset}</>
                )}
              </button>

              {validateStatus && !isRefreshing && validateStatus.exitcode != null && (
                <span className={`inline-flex items-center gap-1 text-[10px] font-bold ${
                  validateStatus.exitcode === 0
                    ? 'text-emerald-400'
                    : validateStatus.cancelled
                    ? 'text-amber-400'
                    : 'text-red-400'
                }`}>
                  {validateStatus.exitcode === 0
                    ? <><Check size={11} aria-hidden="true" /> concluído</>
                    : validateStatus.cancelled
                    ? <><Ban size={11} aria-hidden="true" /> cancelado</>
                    : <><X size={11} aria-hidden="true" /> falhou</>}
                </span>
              )}

              {isRefreshing && (
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setShowLog(v => !v)}
                    className="min-h-9 rounded px-2 text-[10px] text-ink-500 underline hover:text-ink-400 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
                  >
                    {showLog ? 'ocultar log' : 'ver log'}
                  </button>
                  <button
                    onClick={() => { if (backendReady) cancelRefresh() }}
                    disabled={!backendReady}
                    className="min-h-9 rounded px-2 text-[10px] text-red-400 underline hover:text-red-300 focus:outline-none focus:ring-2 focus:ring-red-500/30 disabled:cursor-not-allowed disabled:opacity-40"
                    title="Cancelar validação"
                  >
                    cancelar
                  </button>
                </div>
              )}
            </div>

            {showLog && lastLines.length > 0 && (
              <div className="max-h-40 space-y-0.5 overflow-y-auto rounded-xl border border-white/10 bg-black/30 p-3 font-mono text-[10px] text-ink-500" aria-live="polite">
                {lastLines.map((line, i) => (
                  <div key={i} className="truncate">{line}</div>
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === 'overview' && <OperationsOverview backendReady={backendReady} />}

        {activeTab === 'stats' && <StatsPanel backendReady={backendReady} embedded />}

        {/* ── Pipeline tab ── */}
        {activeTab === 'pipeline' && (
          <PipelinePanel disabled={!backendReady} onJobComplete={onPlaylistUpdated} />
        )}

        {/* ── Kodi tab ── */}
        {activeTab === 'kodi' && (
          <KodiPanel backendReady={backendReady} />
        )}

        {/* ── Insights tab ── */}
        {activeTab === 'insights' && (
          <RunInsightsPanel backendReady={backendReady} />
        )}

        {/* ── Playlists e histórico tab ── */}
        {activeTab === 'history' && (
          <RunHistoryPanel backendReady={backendReady} onPlaylistUpdated={onPlaylistUpdated} />
        )}
      </div>
    </section>
  )
}
