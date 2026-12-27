import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useMediaQuery } from '@/lib/media'

const LOOK = 'z-30 overflow-y-auto border-white/10 bg-[#0b0b12]/95 p-1 shadow-2xl backdrop-blur'

/**
 * Lista de faixas (áudio, legenda) acima do botão. No celular em pé o vídeo
 * tem uns 200 px de altura e a lista sairia por cima e pela lateral: lá ela
 * vira uma folha no rodapé, fora da área do vídeo.
 */
export default function TrackMenu({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const sheet = useMediaQuery('(max-width: 639px) and (orientation: portrait)')
  if (!sheet) {
    return <div role="menu" aria-label={label} className={`${LOOK} absolute bottom-full right-0 mb-2 max-h-64 w-56 rounded-xl border`}>{children}</div>
  }
  return createPortal(
    <div className="fixed inset-0 z-[80]" onClick={onClose}>
      <div role="menu" aria-label={label} onClick={event => event.stopPropagation()} className={`${LOOK} absolute inset-x-0 bottom-0 max-h-[60dvh] rounded-t-2xl border-t pb-[calc(env(safe-area-inset-bottom)+0.5rem)]`}>
        <p className="px-3 pb-1 pt-2 text-xs font-semibold text-ink-400">{label}</p>
        {children}
      </div>
    </div>,
    document.body,
  )
}
