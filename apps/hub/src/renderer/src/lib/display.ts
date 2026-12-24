import { countryCode } from './country'

// Limpeza de rótulos vindos das playlists para exibição. Os dados originais
// continuam intactos (busca, favoritos e player usam o título cru).

const FLAG_PATTERN = /[\u{1F1E6}-\u{1F1FF}]{2}/gu
const OPTION_SUFFIX = /\s*\((?:op|opção|opcao|option)\.?\s*\d+\)\s*$/iu

/** Remove bandeiras emoji que vêm no nome da fonte: o país vai num selo próprio. */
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

// HUB-09: nome legível da fonte, derivado do nome do registro
// ("rsrch40-alice-tv-m3u" vira "Alice TV"). As mesmas regras estão em
// `_friendly_source_name` (servidor) e em `ChannelGrouping.kt`; a fixture
// tests/fixtures/source_names.json confere os três.
const SOURCE_PREFIX = /^(?:rsrch|disc|tg|seed|crawl|gh|ext)\d*$/
const SOURCE_TRAILING = new Set(['m3u', 'm3u8', 'list', 'lista', 'playlist', 'index', 'raw', 'main', 'master'])
const SOURCE_TRAILING_RE = /^(?:m3u8?|lista|list)\d+$|^\d+$/
const SOURCE_ACRONYMS = new Set(['tv', 'fm', 'am', 'hd', 'tcl', 'uk', 'us', 'iptv', 'fast', 'hls', 'epg', 'vod'])
const SOURCE_ACRONYM_RE = /^(?:tv|fm)\d+$/

/** Nome legível da fonte; "Fonte" quando nada sobra do nome técnico. */
export function friendlySourceName(slug: string): string {
  const tokens = slug.trim().toLowerCase().split(/[-_.\s]+/).filter(Boolean)
  let start = 0
  let country = false
  while (start < tokens.length) {
    const token = tokens[start]
    if (SOURCE_PREFIX.test(token) || token === 'global') {
      start += 1
    } else if (!country && /^[a-z]{2}$/.test(token)) {
      // Só um código de país: "br-rc" é a fonte "Rc".
      country = true
      start += 1
    } else {
      break
    }
  }
  let end = tokens.length
  while (end > start && (SOURCE_TRAILING.has(tokens[end - 1]) || SOURCE_TRAILING_RE.test(tokens[end - 1]))) {
    end -= 1
  }
  const words = tokens.slice(start, end).map(token =>
    SOURCE_ACRONYMS.has(token) || SOURCE_ACRONYM_RE.test(token)
      ? token.toUpperCase()
      : token.charAt(0).toUpperCase() + token.slice(1),
  )
  return words.join(' ') || 'Fonte'
}

interface SourceLike {
  source?: string
  country?: string
  health?: string
  audio?: string
}

const AUDIO_NOTES: Record<string, string> = { legendado: 'legendado', dublado: 'dublado', dual: 'dual áudio' }

/**
 * Rótulo de cada fonte de um grupo. Quando várias fontes têm o mesmo nome
 * (5× "disc26-annasophia-tv2"), numera para que dê para diferenciá-las.
 * Card com edições de vários países ganha a sigla de cada uma (ESPN Brasil
 * e ESPN Latin America no mesmo seletor), e fonte que não está funcionando
 * diz por quê, para ninguém escolher às cegas.
 */
export function sourceLabels(sources: SourceLike[]): string[] {
  const names = sources.map(item => friendlySourceName(item.source ?? ''))
  const counts = new Map<string, number>()
  for (const name of names) {
    counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  const countries = new Set(sources.map(item => item.country ?? ''))
  const showCountry = countries.size > 1
  return sources.map((item, index) => {
    const name = names[index]
    let label = (counts.get(name) ?? 0) > 1 ? `Fonte ${index + 1} · ${name}` : name
    if (showCountry) label = `${countryCode(item.country) ?? 'Global'} · ${label}`
    const audio = AUDIO_NOTES[item.audio ?? '']
    if (audio) label = `${label} · ${audio}`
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
