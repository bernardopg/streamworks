import { readFileSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { countryCode, countryName, preferredCountry } from './country'

describe('country presentation', () => {
  it('converte os países conhecidos em sigla e rótulo acessível', () => {
    expect(countryCode('br')).toBe('BR')
    expect(countryName('US')).toBe('Estados Unidos')
  })

  it('não inventa sigla para metadado ausente ou inválido', () => {
    expect(countryCode('')).toBeNull()
    expect(countryCode('Brasil')).toBeNull()
  })

  it('escolhe o país preferido pelo idioma, com Brasil como padrão', () => {
    expect(preferredCountry(['pt-PT', 'pt-BR'])).toBe('PT')
    expect(preferredCountry(['en', 'es_AR'])).toBe('AR')
    expect(preferredCountry(['pt'])).toBe('BR')
    expect(preferredCountry([])).toBe('BR')
    expect(preferredCountry()).toMatch(/^[A-Z]{2}$/)
  })
})


const fixture = JSON.parse(
  readFileSync(path.resolve(__dirname, '../../../../../../tests/fixtures/catalog_parity.json'), 'utf-8'),
).countries as { raw: string; code: string | null; label: string | null }[]

it.each(fixture)('exibe a sigla e o rótulo do catálogo para "$raw"', ({ raw, code, label }) => {
  expect(countryCode(raw)).toBe(code)
  expect(countryName(raw)).toBe(label)
})
