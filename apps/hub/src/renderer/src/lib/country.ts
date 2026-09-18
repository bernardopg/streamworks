const COUNTRY_NAMES: Record<string, string> = {
  AR: 'Argentina',
  BR: 'Brasil',
  CL: 'Chile',
  CO: 'Colômbia',
  ES: 'Espanha',
  GB: 'Reino Unido',
  MX: 'México',
  PT: 'Portugal',
  US: 'Estados Unidos',
}

const DISPLAY_NAMES = typeof Intl.DisplayNames === 'function'
  ? new Intl.DisplayNames(['pt-BR'], { type: 'region' })
  : null

function isoCode(value: string | undefined): string | null {
  const code = value?.trim().toUpperCase() ?? ''
  return /^[A-Z]{2}$/.test(code) ? code : null
}

export function countryFlag(value: string | undefined): string | null {
  const code = isoCode(value)
  if (!code) return null
  return String.fromCodePoint(...[...code].map(letter => 0x1F1E6 + letter.charCodeAt(0) - 65))
}

export function countryName(value: string | undefined): string | null {
  const code = isoCode(value)
  return code ? COUNTRY_NAMES[code] ?? DISPLAY_NAMES?.of(code) ?? code : null
}
