import type { BackendStateResponse, Category } from '@/types'

interface Props {
  categories: Category[]
  backendState: BackendStateResponse | null
  backendReady: boolean
  mpvAvailable: boolean
  activeCategory: string
}

function formatCount(value: number): string {
  return new Intl.NumberFormat('pt-BR', { notation: value > 9999 ? 'compact' : 'standard', maximumFractionDigits: 1 }).format(value)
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

export default function StatusOverview({ categories, backendState, backendReady, mpvAvailable, activeCategory }: Props) {
  const totalChannels = categories.find(cat => cat.slug === 'todos')?.count
    ?? categories.reduce((sum, cat) => sum + (cat.slug === 'destaque' ? 0 : cat.count), 0)
  const active = categories.find(cat => cat.slug === activeCategory)
  const mpvRunning = Boolean(backendState?.mpv?.running)
  const hlsProxy = Boolean(backendState?.hls_proxy)

  return (
    <section className="mx-7 -mt-5 rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-3 shadow-card backdrop-blur-2xl">
      <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Pill ok={backendReady} label={backendReady ? 'backend ativo' : 'backend iniciando'} />
          <Pill ok={hlsProxy} label={hlsProxy ? 'proxy pronto' : 'proxy aguardando'} />
          <Pill ok={mpvAvailable} label={mpvAvailable ? 'mpv disponível' : 'mpv não detectado'} />
          {mpvRunning && backendState?.mpv?.title && (
            <span className="min-w-0 truncate rounded-full border border-emerald-400/20 bg-emerald-400/10 px-2.5 py-1 text-xs font-semibold text-emerald-200">
              Tocando no mpv: {backendState.mpv.title}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-5">
          <Metric value={formatCount(totalChannels)} label="canais" />
          <Metric value={formatCount(categories.length)} label="categorias" />
          <Metric value={active ? formatCount(active.count) : '—'} label="na seção" />
          <a
            href="http://127.0.0.1:8472/"
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center justify-center rounded-xl border border-violet-400/20 bg-violet-400/10 px-3 py-2 text-xs font-black uppercase tracking-[0.16em] text-violet-200 transition hover:border-violet-300/40 hover:bg-violet-400/15 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            title={backendState?.dashboard ? `Dashboard: ${backendState.dashboard}` : 'Abrir dashboard Python'}
          >
            Dashboard ↗
          </a>
        </div>
      </div>
    </section>
  )
}
