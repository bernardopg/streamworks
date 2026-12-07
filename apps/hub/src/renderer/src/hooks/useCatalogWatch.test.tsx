import { renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CategoriesResponse } from '@/types'
import { CATALOG_WATCH_EMPTY_MS, CATALOG_WATCH_MS, catalogSignature, useCatalogWatch } from './useCatalogWatch'

const fetchCategories = vi.hoisted(() => vi.fn())
vi.mock('@/api/client', () => ({ fetchCategories }))

function catalog(runId: string, counts: number[]): CategoriesResponse {
  return { ok: true, run_id: runId, categories: counts.map((count, index) => ({ slug: `c${index}`, title: `C${index}`, count })) }
}

describe('useCatalogWatch', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    fetchCategories.mockReset()
  })
  afterEach(() => vi.useRealTimers())

  it('assina o catálogo por run, categorias e canais', () => {
    expect(catalogSignature(catalog('r1', [3, 4]))).toBe('r1:2:7')
    expect(catalogSignature({ categories: [] })).toBe(':0:0')
  })

  it('carrega o catálogo que chega depois da abertura e confere mais devagar em seguida', async () => {
    let signature: string | null = catalogSignature(catalog('', []))
    const onChange = vi.fn((response: CategoriesResponse) => { signature = catalogSignature(response) })
    fetchCategories.mockResolvedValueOnce(catalog('', [])).mockResolvedValue(catalog('r1', [5]))
    renderHook(() => useCatalogWatch(true, () => signature, onChange))

    // Catálogo vazio: intervalo curto, e nada muda enquanto o backend responde vazio.
    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_EMPTY_MS)
    expect(fetchCategories).toHaveBeenCalledTimes(1)
    expect(onChange).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_EMPTY_MS)
    expect(onChange).toHaveBeenCalledTimes(1)
    expect(signature).toBe('r1:1:5')

    // Com catálogo, o mesmo run não dispara de novo e o intervalo é o longo.
    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_EMPTY_MS * 3)
    expect(fetchCategories).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_MS)
    expect(fetchCategories).toHaveBeenCalledTimes(3)
    expect(onChange).toHaveBeenCalledTimes(1)
  })

  it('avisa quando o backend publica outro run', async () => {
    const signature = catalogSignature(catalog('r1', [5]))
    const onChange = vi.fn()
    fetchCategories.mockResolvedValue(catalog('r2', [6]))
    renderHook(() => useCatalogWatch(true, () => signature, onChange))
    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_MS)
    expect(onChange).toHaveBeenCalledWith(catalog('r2', [6]))
  })

  it('tolera falha e resposta recusada, não consulta em segundo plano e para ao desmontar', async () => {
    const onChange = vi.fn()
    fetchCategories.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ ok: false, categories: [] }).mockResolvedValue(catalog('r9', [1]))
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    const { unmount } = renderHook(() => useCatalogWatch(true, () => 'r1:1:5', onChange))

    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_MS)
    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_MS)
    expect(fetchCategories).toHaveBeenCalledTimes(2)
    expect(onChange).not.toHaveBeenCalled()

    visibility.mockReturnValue('hidden')
    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_MS)
    expect(fetchCategories).toHaveBeenCalledTimes(2)

    unmount()
    visibility.mockReturnValue('visible')
    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_MS * 2)
    expect(fetchCategories).toHaveBeenCalledTimes(2)
    visibility.mockRestore()
  })

  it('não agenda nada desligado', async () => {
    renderHook(() => useCatalogWatch(false, () => null, vi.fn()))
    await vi.advanceTimersByTimeAsync(CATALOG_WATCH_MS * 2)
    expect(fetchCategories).not.toHaveBeenCalled()
  })
})
