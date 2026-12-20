import type { AddonItem } from '@/api/client'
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

// O mesmo vale para um título achado nos addons: a ficha dele, com episódios e
// fontes, é a da prateleira de addons do Cinema.

export const ADDON_TITLE_INTENT_EVENT = 'streamworks:open-addon-title'

let pendingAddonTitle: AddonItem | null = null

export function openAddonTitle(item: AddonItem): void {
  pendingAddonTitle = item
  window.dispatchEvent(new Event(ADDON_TITLE_INTENT_EVENT))
}

export function peekAddonTitle(): AddonItem | null {
  return pendingAddonTitle
}

export function takeAddonTitle(): AddonItem | null {
  const item = pendingAddonTitle
  pendingAddonTitle = null
  return item
}
