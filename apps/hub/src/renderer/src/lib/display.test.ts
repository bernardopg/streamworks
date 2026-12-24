import { describe, expect, it } from 'vitest'
import { readFileSync } from 'fs'
import path from 'path'
import { displayTitle, friendlySourceName, resolutionLabel, sourceLabels, stripFlags } from './display'

const SOURCE_NAMES = JSON.parse(
  readFileSync(path.resolve(__dirname, '../../../../../../tests/fixtures/source_names.json'), 'utf-8'),
) as { cases: { slug: string; name: string }[] }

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
      'Fonte 1 · A', 'Fonte 2 · A', 'B', 'Fonte',
    ])
    // Nomes técnicos diferentes que viram o mesmo nome legível também numeram.
    expect(sourceLabels([{ source: 'br-exemplo-lista1' }, { source: 'br-exemplo-lista2' }])).toEqual([
      'Fonte 1 · Exemplo', 'Fonte 2 · Exemplo',
    ])
  })

  it('marca a edição e a saúde da fonte', () => {
    expect(sourceLabels([
      { source: 'a', country: 'BR' },
      { source: 'b', country: 'AR', health: 'instavel' },
      { source: 'c', health: 'falhou' },
    ])).toEqual(['BR · A', 'AR · B · instável', 'Global · C · falhou'])
    expect(sourceLabels([{ source: 'a', country: 'BR', health: 'ok' }])).toEqual(['A'])
    expect(sourceLabels([{ source: 'a', audio: 'dublado' }, { source: 'b', audio: 'dual', health: 'falhou' }])).toEqual([
      'A · dublado', 'B · dual áudio · falhou',
    ])
  })

  it('deriva o nome legível da fonte como o servidor e o Android (HUB-09)', () => {
    expect(SOURCE_NAMES.cases.length).toBeGreaterThan(10)
    for (const { slug, name } of SOURCE_NAMES.cases) {
      expect(friendlySourceName(slug), slug).toBe(name)
    }
    expect(sourceLabels([{ source: 'rsrch40-alice-tv-m3u' }])).toEqual(['Alice TV'])
  })

  it('formata resolução', () => {
    expect(resolutionLabel(720)).toBe('720p')
    expect(resolutionLabel(2160)).toBe('4K')
    expect(resolutionLabel(0)).toBe('')
    expect(resolutionLabel(Number.NaN)).toBe('')
  })
})
