import { describe, expect, it } from 'vitest'
import { countryFlag, countryName, preferredCountry } from './country'

describe('country presentation', () => {
  it('converte os países conhecidos em bandeira e rótulo acessível', () => {
    expect(countryFlag('br')).toBe('🇧🇷')
    expect(countryName('US')).toBe('Estados Unidos')
  })

  it('não inventa bandeira para metadado ausente ou inválido', () => {
    expect(countryFlag('')).toBeNull()
    expect(countryFlag('Brasil')).toBeNull()
  })

  it('escolhe o país preferido pelo idioma, com Brasil como padrão', () => {
    expect(preferredCountry(['pt-PT', 'pt-BR'])).toBe('PT')
    expect(preferredCountry(['en', 'es_AR'])).toBe('AR')
    expect(preferredCountry(['pt'])).toBe('BR')
    expect(preferredCountry([])).toBe('BR')
    expect(preferredCountry()).toMatch(/^[A-Z]{2}$/)
  })
})

