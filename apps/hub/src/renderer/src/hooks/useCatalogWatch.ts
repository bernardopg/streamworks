import { useEffect, useRef } from 'react'
import { fetchCategories } from '@/api/client'
import type { CategoriesResponse } from '@/types'

/** Intervalo normal: a playlist remota é conferida pelo backend a cada 15 min. */
export const CATALOG_WATCH_MS = 60_000
/** Sem catálogo ainda (primeira execução, sincronização em curso): confere logo. */
export const CATALOG_WATCH_EMPTY_MS = 4_000

/** Identidade do catálogo carregado: muda quando o backend publica outro. */
export function catalogSignature(response: Pick<CategoriesResponse, 'run_id' | 'categories'>): string {
  const channels = response.categories.reduce((total, category) => total + category.count, 0)
  return `${response.run_id ?? ''}:${response.categories.length}:${channels}`
}

/**
 * Avisa quando o backend passa a servir outro catálogo.
 *
 * As categorias eram lidas uma vez, na abertura. No primeiro uso o backend
 * ainda estava baixando a playlist remota, respondia vazio, e o Hub ficava sem
 * canais até ser reaberto; o mesmo valia para o catálogo novo de cada dia.
 */
export function useCatalogWatch(
  enabled: boolean,
  currentSignature: () => string | null,
  onChange: (response: CategoriesResponse) => void,
): void {
  const onChangeRef = useRef(onChange)
  const signatureRef = useRef(currentSignature)
  useEffect(() => {
    onChangeRef.current = onChange
    signatureRef.current = currentSignature
  }, [currentSignature, onChange])

  useEffect(() => {
    if (!enabled) return
    let stopped = false
    let timer = 0
    const schedule = (empty: boolean) => {
      timer = window.setTimeout(() => void tick(), empty ? CATALOG_WATCH_EMPTY_MS : CATALOG_WATCH_MS)
    }
    const tick = async () => {
      let empty = false
      try {
        // Janela em segundo plano não consulta, mas continua agendada.
        if (document.visibilityState !== 'hidden') {
          const response = await fetchCategories()
          if (stopped) return
          if (response.ok) {
            empty = response.categories.length === 0
            if (catalogSignature(response) !== signatureRef.current()) onChangeRef.current(response)
          }
        }
      } catch {
        /* backend reiniciando: tenta de novo no próximo ciclo */
      }
      if (!stopped) schedule(empty)
    }
    schedule(signatureRef.current() === null || signatureRef.current()?.split(':')[1] === '0')
    return () => {
      stopped = true
      window.clearTimeout(timer)
    }
  }, [enabled])
}
