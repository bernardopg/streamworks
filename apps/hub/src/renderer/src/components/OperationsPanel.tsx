import type { BackendStateResponse, Category } from '@/types'
import RemoteStatusPanel from './RemoteStatusPanel'
import StatusOverview from './StatusOverview'
import type { OperationsTab } from '@/lib/routes'

interface Props {
  categories: Category[]
  backendState: BackendStateResponse | null
  backendReady: boolean
  backendError?: string | null
  mpvAvailable: boolean
  onPlaylistUpdated: () => void
  tab: OperationsTab
  onTabChange: (tab: OperationsTab) => void
}

export default function OperationsPanel({ backendError, ...statusProps }: Props) {
  const backendLabel = statusProps.backendState?.backend_mode === 'docker-local'
    ? 'Docker local'
    : 'Backend local'
  return (
    <section className="min-h-full px-[var(--page-pad)] py-7 sm:py-10" aria-label="Operações do backend">
      <div className="mx-auto w-full max-w-6xl">
        <header className="mb-6 max-w-3xl">
          <div className="mb-2 text-[10px] font-black uppercase tracking-[0.24em] text-violet-300">
            {backendLabel}
          </div>
          <h1 className="text-2xl font-black tracking-tight text-white sm:text-3xl">Operações</h1>
          <p className="mt-2 text-sm leading-6 text-ink-500">
            Rede, VPN, agendamentos e integrações do backend num só lugar. Valide a lista, execute etapas do pipeline, acompanhe as estatísticas e configure o Kodi.
          </p>
        </header>
        {backendError && (
          <div
            role="alert"
            className="mb-4 rounded-xl border border-red-400/25 bg-red-400/10 px-4 py-3 text-sm text-red-200"
          >
            {backendError}
          </div>
        )}
        <RemoteStatusPanel
          backendReady={statusProps.backendReady}
          backendState={statusProps.backendState}
        />
        <StatusOverview {...statusProps} />
      </div>
    </section>
  )
}
