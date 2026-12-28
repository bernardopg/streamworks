import { useState } from 'react'

/** ADD-24: aviso discreto de addon que não respondeu, com nova tentativa. */
export default function AddonNotice({ text, onRetry }: { text: string; onRetry: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const retry = async () => {
    setBusy(true)
    await onRetry()
    setBusy(false)
  }
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-xs text-amber-200/80">
      <span role="status">{text}</span>
      <button type="button" onClick={() => void retry()} disabled={busy} className="rounded-lg border border-white/15 px-2.5 py-1 text-[11px] font-bold text-ink-100 hover:bg-white/10 disabled:opacity-50 touch:min-h-11">
        {busy ? 'Tentando…' : 'Tentar de novo'}
      </button>
    </div>
  )
}
