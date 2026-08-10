import { describe, expect, it } from 'vitest'
import { countryFlag, countryName } from './country'

describe('country presentation', () => {
  it('converte os países conhecidos em bandeira e rótulo acessível', () => {
    expect(countryFlag('br')).toBe('🇧🇷')
    expect(countryName('US')).toBe('Estados Unidos')
  })

  it('não inventa bandeira para metadado ausente ou inválido', () => {
    expect(countryFlag('')).toBeNull()
    expect(countryFlag('Brasil')).toBeNull()
  })
})
