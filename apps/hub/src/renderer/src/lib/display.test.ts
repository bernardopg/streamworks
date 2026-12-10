import { describe, expect, it } from 'vitest'
import { displayTitle, resolutionLabel, sourceLabels, stripFlags } from './display'

describe('display', () => {
  it('remove bandeiras e sufixo de opção', () => {
    expect(stripFlags('ESPN 1 🇦🇷')).toBe('ESPN 1')
    expect(stripFlags('🇧🇷')).toBe('🇧🇷')
    expect(displayTitle('ESPN 1 🇦🇷 (Op. 1)')).toBe('ESPN 1')
    expect(displayTitle('Globo (opção 2)')).toBe('Globo')
    expect(displayTitle('(Op. 1)')).toBe('(Op. 1)')
  })

  it('numera fontes com nome repetido', () => {
    expect(sourceLabels([{ source: 'a' }, { source: 'a' }, { source: 'b' }, {}])).toEqual([
      'Fonte 1 · a', 'Fonte 2 · a', 'b', 'fonte',
    ])
  })

  it('marca a edição e a saúde da fonte', () => {
    expect(sourceLabels([
      { source: 'a', country: 'BR' },
      { source: 'b', country: 'AR', health: 'instavel' },
      { source: 'c', health: 'falhou' },
    ])).toEqual(['🇧🇷 a', '🇦🇷 b · instável', '🌐 c · falhou'])
    expect(sourceLabels([{ source: 'a', country: 'BR', health: 'ok' }])).toEqual(['a'])
  })

  it('formata resolução', () => {
    expect(resolutionLabel(720)).toBe('720p')
    expect(resolutionLabel(2160)).toBe('4K')
    expect(resolutionLabel(0)).toBe('')
    expect(resolutionLabel(Number.NaN)).toBe('')
  })
})
