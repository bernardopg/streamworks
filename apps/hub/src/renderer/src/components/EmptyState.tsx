import type { ReactNode } from 'react'
import { CircleDashed } from 'lucide-react'

interface Props {
  icon?: ReactNode
  title: string
  message: string
  actionLabel?: string
  onAction?: () => void
}

/** Estado vazio reutilizável (favoritos sem itens, filtro sem match, seção vazia). */
export default function EmptyState({ icon, title, message, actionLabel, onAction }: Props) {
  return (
    <div className="animate-fade-in rounded-2xl border border-white/10 bg-bg-surface/60 px-[var(--page-pad)] py-10 text-center sm:py-12">
      <div className="mb-3 flex justify-center text-ink-500" aria-hidden="true">
        {icon ?? <CircleDashed size={40} />}
      </div>
      <h2 className="mb-2 text-base font-bold text-ink-200">{title}</h2>
      <p className="mx-auto max-w-lg text-sm leading-relaxed text-ink-400">{message}</p>
      {actionLabel && onAction && (
        <button onClick={onAction} className="btn-ghost mt-6 text-sm">
          {actionLabel}
        </button>
      )}
    </div>
  )
}
