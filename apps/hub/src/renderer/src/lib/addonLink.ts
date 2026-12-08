// ADD-04: link de instalação de addon. Chega pela rota `#/install-addon/<url>`
// (link ou QR para a PWA) ou, no Electron, por `streamworks://addon?url=…`.
// O link só preenche o campo de instalação: instalar continua sendo um toque
// do usuário, depois de conferir o endereço.

const KEY = 'streamworks.pendingAddonUrl'
const PREFIX = '#/install-addon/'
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

export function takeAddonLink(): string | null {
  const url = peekAddonLink()
  if (url !== null) storage()?.removeItem(KEY)
  return url
}
