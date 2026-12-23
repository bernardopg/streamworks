import { countryCode, countryName } from '@/lib/country'

/** Sigla do país da edição: é o que separa a ESPN do Brasil da dos Estados Unidos. */
export default function CountryBadge({ country }: { country: string | undefined }) {
  const code = countryCode(country)
  if (!code) return null
  const name = countryName(country) ?? code
  return (
    <span className="quality-badge flex-shrink-0 border-white/20 bg-black/35 text-ink-200" aria-label={name} title={name}>
      {code}
    </span>
  )
}
