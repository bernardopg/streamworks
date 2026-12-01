import { describe, expect, it } from 'vitest'
import { visibleBrands } from './brandList'

const sports = Array.from({ length: 5 }, (_, i) => ({ brand: `S${i}`, kind: 'sport' }))
const brands = Array.from({ length: 40 }, (_, i) => ({ brand: `B${i}`, kind: 'brand' }))

describe('visibleBrands', () => {
  it('limita cada tipo separadamente e conta o que ficou de fora', () => {
    const { items, hidden } = visibleBrands([...sports, ...brands], 3, null)
    expect(items.map(item => item.brand)).toEqual(['S0', 'S1', 'S2', 'B0', 'B1', 'B2'])
    expect(hidden).toBe(39)
  })

  it('mantém a emissora ativa mesmo fora do recorte', () => {
    const { items } = visibleBrands(brands, 2, 'B30')
    expect(items.map(item => item.brand)).toEqual(['B0', 'B1', 'B30'])
  })

  it('lista pequena aparece inteira', () => {
    expect(visibleBrands(sports, 12, null)).toEqual({ items: sports, hidden: 0 })
  })
})
