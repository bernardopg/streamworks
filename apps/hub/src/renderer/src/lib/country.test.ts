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

