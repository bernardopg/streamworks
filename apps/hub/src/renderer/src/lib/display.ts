import { countryFlag } from './country'

// Limpeza de rótulos vindos das playlists para exibição. Os dados originais
// continuam intactos (busca, favoritos e player usam o título cru).

const FLAG_PATTERN = /[\u{1F1E6}-\u{1F1FF}]{2}/gu
const OPTION_SUFFIX = /\s*\((?:op|opção|opcao|option)\.?\s*\d+\)\s*$/iu

/** Remove bandeiras emoji: o card já mostra o país num selo próprio. */
export function stripFlags(title: string): string {
  return title.replace(FLAG_PATTERN, '').replace(/\s{2,}/g, ' ').trim() || title
}

/** Título para o player: sem bandeira e sem o sufixo "(Op. N)" da fonte. */
export function displayTitle(title: string): string {
  return stripFlags(title).replace(OPTION_SUFFIX, '').trim() || title
}

const HEALTH_NOTES: Record<string, string> = {
  instavel: 'instável',
  falhou: 'falhou',
  descansando: 'descansando',
  nao_testado: 'não testado',
}

interface SourceLike {
  source?: string
  country?: string
  health?: string
}

/**
 * Rótulo de cada fonte de um grupo. Quando várias fontes têm o mesmo nome
 * (5× "disc26-annasophia-tv2"), numera para que dê para diferenciá-las.
 * Card com edições de vários países ganha a bandeira de cada uma (ESPN Brasil
 * e ESPN Latin America no mesmo seletor), e fonte que não está funcionando
 * diz por quê, para ninguém escolher às cegas.
 */
export function sourceLabels(sources: SourceLike[]): string[] {
  const counts = new Map<string, number>()
  for (const item of sources) {
    const name = item.source || 'fonte'
    counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  const countries = new Set(sources.map(item => item.country ?? ''))
  const showCountry = countries.size > 1
  return sources.map((item, index) => {
    const name = item.source || 'fonte'
    let label = (counts.get(name) ?? 0) > 1 ? `Fonte ${index + 1} · ${name}` : name
    if (showCountry) label = `${countryFlag(item.country) ?? '🌐'} ${label}`
    const note = HEALTH_NOTES[item.health ?? '']
    return note ? `${label} · ${note}` : label
  })
}

/** "720p" a partir da altura real do vídeo; vazio quando desconhecida. */
export function resolutionLabel(height: number): string {
  if (!Number.isFinite(height) || height <= 0) return ''
  if (height >= 2000) return '4K'
  return `${height}p`
}
