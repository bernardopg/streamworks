import type { VodSeries } from '@/types'

// A busca geral acha uma série, mas quem lista temporadas e episódios é o
// Cinema. A série escolhida fica aqui até o Cinema abrir a ficha dela: montado
// agora (lê no estado inicial) ou já em tela (ouve o evento).

export const SERIES_INTENT_EVENT = 'streamworks:open-series'

let pending: VodSeries | null = null

export function openSeries(series: VodSeries): void {
  pending = series
  window.dispatchEvent(new Event(SERIES_INTENT_EVENT))
}

export function peekSeries(): VodSeries | null {
  return pending
}

export function takeSeries(): VodSeries | null {
  const series = pending
  pending = null
  return series
}
