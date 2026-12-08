// ADD-06: preferências que valem para os streams de addons.
//
// - Áudio: "dublado" ou "legendado" vem antes dentro da mesma qualidade
//   (o servidor ordena com `?audio=`).
// - `bingeGroup`: o grupo do stream que tocou o último episódio de uma série.
//   No episódio seguinte, o stream do mesmo grupo vem primeiro (`?binge=`):
//   mesmo release, mesma qualidade, mesmo idioma.

export type AudioPreference = '' | 'dub' | 'leg'

export const AUDIO_KEY = 'iptv_addon_audio'
const BINGE_KEY = 'iptv_addon_binge_v1'
/** Séries lembradas; a mais antiga sai primeiro. */
const MAX_SERIES = 100

function read(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function write(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* armazenamento cheio ou bloqueado: a preferência só não persiste */
  }
}

export function audioPreference(): AudioPreference {
  const value = read(AUDIO_KEY)
  return value === 'dub' || value === 'leg' ? value : ''
}

export function setAudioPreference(value: AudioPreference): void {
  write(AUDIO_KEY, value)
}

type BingeMap = Record<string, { group: string; at: number }>

function bingeMap(): BingeMap {
  try {
    const parsed = JSON.parse(read(BINGE_KEY) ?? '{}') as unknown
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed as BingeMap : {}
  } catch {
    return {}
  }
}

/** Grupo do último stream tocado nesta série, ou vazio. */
export function bingeGroupFor(series: string): string {
  const entry = bingeMap()[series]
  return entry && typeof entry.group === 'string' ? entry.group : ''
}

export function rememberBingeGroup(series: string, group: string, now = Date.now()): void {
  if (!series || !group) return
  const map = bingeMap()
  map[series] = { group, at: now }
  const kept = Object.entries(map)
    .filter(([, entry]) => entry && typeof entry.at === 'number')
    .sort(([, a], [, b]) => b.at - a.at)
    .slice(0, MAX_SERIES)
  write(BINGE_KEY, JSON.stringify(Object.fromEntries(kept)))
}

/** Chave do progresso de um título de addon: a mesma para qualquer addon que o entregue. */
export function addonProgressKey(kind: string, id: string): string {
  return `addon:${kind}:${id}`
}
