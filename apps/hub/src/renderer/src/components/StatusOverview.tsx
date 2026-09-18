import { useEffect, useState } from 'react'
import type { BackendStateResponse, Category, ValidationPreset } from '@/types'
import { apiBase, fetchValidationPresets } from '@/api/client'
import { usePlaylistRefresh } from '@/hooks/usePlaylistRefresh'
import PipelinePanel from './PipelinePanel'
import KodiPanel from './KodiPanel'
import RunInsightsPanel from './RunInsightsPanel'
import RunHistoryPanel from './RunHistoryPanel'

type Tab = 'validate' | 'pipeline' | 'kodi' | 'insights' | 'history'

interface Props {
  categories: Category[]
  backendState: BackendStateResponse | null
  backendReady: boolean
  mpvAvailable: boolean
  activeCategory?: string
  onPlaylistUpdated?: () => void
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
    <div className="min-w-0 border-l border-white/10 pl-4 first:border-l-0 first:pl-0">
      <div className="truncate text-lg font-black leading-none text-white">{value}</div>
      <div className="mt-1 text-[10px] font-bold uppercase tracking-[0.18em] text-ink-600">{label}</div>
    </div>
  )
}

type PresetOption = Pick<ValidationPreset, 'id' | 'label' | 'hint'>

const FALLBACK_PRESETS: PresetOption[] = [
  { id: 'fast', label: 'Rápido', hint: '64w · 5s' },
  { id: 'moderate', label: 'Moderado', hint: '32w · 15s' },
  { id: 'thorough', label: 'Completo', hint: '16w · 30s' },
]

export default function StatusOverview({ categories, backendState, backendReady, mpvAvailable, activeCategory, onPlaylistUpdated }: Props) {
  const totalChannels = categories.find(cat => cat.slug === 'todos')?.count
    ?? categories.reduce((sum, cat) => sum + (cat.slug === 'destaque' ? 0 : cat.count), 0)
  const active = categories.find(cat => cat.slug === activeCategory)
  const mpvRunning = Boolean(backendState?.mpv?.running)
  const hlsProxy = Boolean(backendState?.hls_proxy)

  const [showLog, setShowLog] = useState(false)
  const [preset, setPreset] = useState('fast')
  const [presets, setPresets] = useState<PresetOption[]>(FALLBACK_PRESETS)
  const [activeTab, setActiveTab] = useState<Tab>('validate')

  const { status, validateStatus, isRefreshing, startRefresh, cancelRefresh } = usePlaylistRefresh(onPlaylistUpdated)

  useEffect(() => {
    if (!backendReady) return
    let cancelled = false

    fetchValidationPresets()
      .then(response => {
        if (cancelled || !response.ok || response.presets.length === 0) return
        const options = response.presets.map(({ id, label, hint }) => ({ id, label, hint }))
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

  useEffect(() => {
    if (validateStatus?.exitcode != null && validateStatus.exitcode !== 0) setShowLog(true)
  }, [validateStatus?.exitcode])

  const age = status ? formatAge(status.age_seconds) : { label: '…', stale: false, critical: false }

  const lastLines = validateStatus?.log.slice(-6) ?? []

  const TAB_LABELS: Record<Tab, string> = {
    validate: 'Validar',
    pipeline: 'Pipeline',
    kodi: 'Kodi',
    insights: 'Insights',
    history: 'Playlists e histórico',
  }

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

        <div className="flex items-center gap-4 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          <Metric value={formatCount(totalChannels)} label="canais" />
          <Metric value={formatCount(categories.length)} label="categorias" />
          {active && <Metric value={formatCount(active.count)} label="na seção" />}
          <a
            href={`${apiBase()}/`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center justify-center rounded-xl border border-violet-400/20 bg-violet-400/10 px-3 py-2 text-xs font-black uppercase tracking-[0.16em] text-violet-200 transition hover:border-violet-300/40 hover:bg-violet-400/15 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            title={backendState?.dashboard ? `Dashboard: ${backendState.dashboard}` : 'Abrir dashboard Python'}
          >
            Dashboard ↗
          </a>
        </div>
      </div>

      {/* Tab bar */}
      <div className="flex items-center gap-1 overflow-x-auto border-t border-white/8 px-4 pt-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden sm:px-5">
        {(Object.keys(TAB_LABELS) as Tab[]).map(tab => (
          <button
            key={tab}
            onClick={() => setActiveTab(tab)}
            className={`min-h-11 px-4 py-2 text-[11px] font-bold uppercase tracking-wider transition-colors ${
              activeTab === tab
                ? 'border-b-2 border-violet-400 text-violet-200'
                : 'text-ink-600 hover:text-ink-300'
            }`}
          >
            {TAB_LABELS[tab]}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <div className="p-4 pt-3 sm:p-5 sm:pt-4">
        {/* ── Validar tab ── */}
        {activeTab === 'validate' && (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              {/* Preset selector */}
              {!isRefreshing && (
                <div className="flex items-center gap-1">
                  {presets.map(p => (
                    <button
                      key={p.id}
                      onClick={() => setPreset(p.id)}
                      title={p.hint}
                      className={`min-h-9 rounded-full border px-3 py-1 text-[10px] font-bold transition ${
                        preset === p.id
                          ? 'border-violet-400/40 bg-violet-400/15 text-violet-200'
                          : 'border-white/10 text-ink-600 hover:text-ink-400'
                      }`}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              )}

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
                  <>&#8635; Validar lista</>
                )}
              </button>

              {validateStatus && !isRefreshing && validateStatus.exitcode != null && (
                <span className={`text-[10px] font-bold ${
                  validateStatus.exitcode === 0
                    ? 'text-emerald-400'
                    : validateStatus.cancelled
                    ? 'text-amber-400'
                    : 'text-red-400'
                }`}>
                  {validateStatus.exitcode === 0
                    ? '✓ concluído'
                    : validateStatus.cancelled
                    ? '⊘ cancelado'
                    : '✗ falhou'}
                </span>
              )}

              {isRefreshing && (
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setShowLog(v => !v)}
                    className="min-h-9 rounded px-2 text-[10px] text-ink-600 underline hover:text-ink-400 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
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
