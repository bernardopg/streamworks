/** Quantas emissoras/modalidades o submenu mostra antes de "Mostrar mais". */
export const SIDEBAR_BRAND_STEP = 12

/**
 * Recorte do submenu de uma categoria: as ``limit`` primeiras de cada tipo
 * (modalidades e emissoras), na ordem do backend, mais a ativa.
 *
 * "Todos os canais" tem milhares de emissoras: renderizar todas punha 14 mil
 * botões no menu lateral e travava o primeiro clique. A lista completa segue no
 * filtro "Emissora" da própria página.
 */
export function visibleBrands<T extends { brand: string; kind?: string }>(
  brands: readonly T[],
  limit: number,
  activeBrand: string | null,
): { items: T[]; hidden: number } {
  const taken = new Map<string, number>()
  const items = brands.filter(entry => {
    const kind = entry.kind ?? 'brand'
    const count = taken.get(kind) ?? 0
    if (count < limit || entry.brand === activeBrand) {
      taken.set(kind, count + 1)
      return true
    }
    return false
  })
  return { items, hidden: brands.length - items.length }
}
