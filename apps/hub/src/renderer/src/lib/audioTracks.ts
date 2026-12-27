// Troca de faixa de áudio (dublado, original, audiodescrição). Cada motor do
// player entrega a lista de um jeito; aqui ela vira os mesmos nomes no menu, e
// a última escolha vale para o próximo título que tiver a mesma língua.

const STORAGE_KEY = 'iptv_audio_track'
const MAX_LABEL = 48
const NO_LANGUAGE = new Set(['und', 'mis', 'mul', 'zxx'])

export interface AudioOption {
  label: string
  /** Língua base (`pt`), vazia quando a fonte não a declara. */
  lang: string
}

export interface AudioMenu {
  /** `null` enquanto o arquivo não foi consultado. */
  options: AudioOption[] | null
  current: number
  pick: (index: number) => void
  /** Consulta sob demanda; falso quando a origem não respondeu. */
  load?: () => Promise<boolean>
}

export interface RawAudioTrack {
  name?: string | null
  lang?: string | null
}

const fold = (text: string) => text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase()

const languageNames = ['pt-BR', 'en'].map(
  locale => new Intl.DisplayNames([locale], { type: 'language', fallback: 'none' }),
)

function language(code: string): { lang: string; names: string[] } {
  try {
    const base = new Intl.Locale(code.trim()).language
    if (NO_LANGUAGE.has(base)) return { lang: '', names: [] }
    const names = [languageNames[0].of(code.trim()), languageNames[0].of(base), languageNames[1].of(base)]
    return { lang: base, names: names.filter((name): name is string => Boolean(name)) }
  } catch {
    // A fonte escreve qualquer coisa no campo de língua.
    return { lang: '', names: [] }
  }
}

/** Nomes do menu: a língua em português e, se disser algo mais, o nome da fonte. */
export function audioOptions(tracks: RawAudioTrack[]): AudioOption[] {
  const seen = new Map<string, number>()
  return tracks.map((track, index) => {
    const { lang, names } = language(track.lang ?? '')
    const own = (track.name ?? '').replace(/\s+/g, ' ').trim()
    const known = names[0] ? names[0][0].toUpperCase() + names[0].slice(1) : ''
    const redundant = fold(own) === fold(track.lang ?? '') || names.some(name => fold(name) === fold(own))
    const says = own && !redundant ? own : ''
    const joined = known && says && !fold(says).includes(fold(names[1] ?? known)) ? `${known} · ${says}` : says || known
    const label = joined.slice(0, MAX_LABEL) || `Faixa ${index + 1}`
    const count = (seen.get(label) ?? 0) + 1
    seen.set(label, count)
    return { label: count > 1 ? `${label} (${count})` : label, lang }
  })
}

export function rememberAudio(option: AudioOption): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(option))
  } catch { /* armazenamento indisponível: a escolha vale só nesta sessão */ }
}

/** Índice da última escolha nesta lista: o mesmo nome ou, sem ele, a mesma língua. */
export function preferredAudio(options: AudioOption[]): number {
  let saved: Partial<AudioOption> | null
  try {
    saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? 'null') as Partial<AudioOption> | null
  } catch {
    return -1
  }
  if (!saved) return -1
  const same = options.findIndex(option => option.label === saved.label)
  return same >= 0 || !saved.lang ? same : options.findIndex(option => option.lang === saved.lang)
}

interface NativeAudioTracks extends EventTarget {
  length: number
  [index: number]: { label: string; language: string; enabled: boolean }
}

/** Safari: as faixas ficam no próprio `<video>`. Chromium e Firefox não as expõem. */
export function watchNativeAudio(video: HTMLVideoElement, show: (menu: AudioMenu) => void): () => void {
  const list = (video as HTMLVideoElement & { audioTracks?: NativeAudioTracks }).audioTracks
  if (!list?.addEventListener) return () => {}
  let applied = false
  const update = () => {
    const tracks = Array.from({ length: list.length }, (_, index) => list[index])
    if (tracks.length < 2) return
    const options = audioOptions(tracks.map(track => ({ name: track.label, lang: track.language })))
    const pick = (index: number) => {
      tracks.forEach((track, at) => { track.enabled = at === index })
      show({ options, current: index, pick })
    }
    const wanted = applied ? -1 : preferredAudio(options)
    applied = true
    if (wanted >= 0) pick(wanted)
    else show({ options, current: tracks.findIndex(track => track.enabled), pick })
  }
  update()
  list.addEventListener('addtrack', update)
  return () => list.removeEventListener('addtrack', update)
}
