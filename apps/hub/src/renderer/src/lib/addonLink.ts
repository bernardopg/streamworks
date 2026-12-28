// ADD-04: link de instalação de addon. Chega pela rota `#/install-addon/<url>`
// (link ou QR para a PWA) ou, no Electron, por `streamworks://addon?url=…`.
// O link só preenche o campo de instalação: instalar continua sendo um toque
// do usuário, depois de conferir o endereço. O QR que a TV mostra chega do
// mesmo jeito, por `#/addon-code/<código>` (ADD-05).

const KEY = 'streamworks.pendingAddonUrl'
const PREFIX = '#/install-addon/'
const CODE_KEY = 'streamworks.pendingAddonCode'
const CODE_PREFIX = '#/addon-code/'
const MAX_URL_LENGTH = 4096
/** Avisa a tela de addons já aberta de que chegou um link. */
export const ADDON_LINK_EVENT = 'streamworks:addon-link'
/** Rota da tela onde fica o campo de instalação. */
export const ADDON_SETTINGS_HASH = '#/operations/settings'

export function installAddonHash(url: string): string {
  return PREFIX + encodeURIComponent(url)
}

/** URL do addon na rota de instalação, ou null para qualquer outra rota. */
export function addonUrlFromHash(hash: string): string | null {
  if (!hash.startsWith(PREFIX)) return null
  try {
    const url = decodeURIComponent(hash.slice(PREFIX.length)).trim()
    return url && url.length <= MAX_URL_LENGTH ? url : null
  } catch {
    return null
  }
}

function storage(): Storage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function stashAddonLink(url: string): void {
  storage()?.setItem(KEY, url)
  window.dispatchEvent(new Event(ADDON_LINK_EVENT))
}

export function peekAddonLink(): string | null {
  return storage()?.getItem(KEY) ?? null
}

/** ADD-05: o código que a TV mostra, sem espaço nem hífen e em maiúsculas. */
export function normalizeTvCode(text: string): string {
  return text.replace(/[\s-]/g, '').toUpperCase()
}

/** Código na rota `#/addon-code/<código>` (o QR da TV), ou null. */
export function tvCodeFromHash(hash: string): string | null {
  if (!hash.startsWith(CODE_PREFIX)) return null
  const code = normalizeTvCode(hash.slice(CODE_PREFIX.length))
  return /^[2-9A-Z]{6}$/.test(code) ? code : null
}

export function stashTvCode(code: string): void {
  storage()?.setItem(CODE_KEY, code)
  window.dispatchEvent(new Event(ADDON_LINK_EVENT))
}

export function peekTvCode(): string | null {
  return storage()?.getItem(CODE_KEY) ?? null
}

export function takeTvCode(): string | null {
  const code = peekTvCode()
  if (code !== null) storage()?.removeItem(CODE_KEY)
  return code
}

export function takeAddonLink(): string | null {
  const url = peekAddonLink()
  if (url !== null) storage()?.removeItem(KEY)
  return url
}
