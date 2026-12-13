import { useSyncExternalStore } from 'react'

export interface ViewportInset {
  /** Quanto a página foi empurrada para cima (o Safari rola ao focar um campo). */
  top: number
  /** Altura coberta embaixo, em geral pelo teclado virtual. */
  bottom: number
}

const NONE = '0,0'

function read(): string {
  const viewport = window.visualViewport
  if (!viewport) return NONE
  const top = Math.max(0, Math.round(viewport.offsetTop))
  const bottom = Math.max(0, Math.round(window.innerHeight - viewport.height - viewport.offsetTop))
  return `${top},${bottom}`
}

function subscribe(listener: () => void): () => void {
  const viewport = window.visualViewport
  if (!viewport) return () => {}
  viewport.addEventListener('resize', listener)
  viewport.addEventListener('scroll', listener)
  return () => {
    viewport.removeEventListener('resize', listener)
    viewport.removeEventListener('scroll', listener)
  }
}

/**
 * Área da janela coberta pelo teclado virtual. No iPhone o teclado não muda o
 * tamanho da página, só o da `visualViewport`: uma camada `fixed` de tela
 * cheia ficava com a metade de baixo atrás dele.
 */
export function useViewportInset(): ViewportInset {
  const [top, bottom] = useSyncExternalStore(subscribe, read, () => NONE).split(',').map(Number)
  return { top, bottom }
}
