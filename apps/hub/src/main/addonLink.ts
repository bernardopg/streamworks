// ADD-04: `streamworks://addon?url=<manifesto>` chega do navegador (página de
// configuração de um addon, link num site) e só preenche o campo de
// instalação. Nada é instalado sem o usuário confirmar no app.

export const ADDON_LINK_SCHEME = 'streamworks'
const MAX_URL_LENGTH = 4096

/** URL do addon dentro de um link `streamworks://addon?url=…`, ou null. */
export function parseAddonLink(raw: string): string | null {
  if (typeof raw !== 'string' || raw.length > MAX_URL_LENGTH + 64) return null
  let link: URL
  try {
    link = new URL(raw)
  } catch {
    return null
  }
  if (link.protocol !== `${ADDON_LINK_SCHEME}:`) return null
  // `streamworks://addon?…` (host) e `streamworks:addon?…` (caminho).
  const target = link.host || link.pathname.replace(/^\/+/, '')
  if (target.replace(/\/+$/, '') !== 'addon') return null
  const url = (link.searchParams.get('url') ?? '').trim()
  if (!url || url.length > MAX_URL_LENGTH) return null
  let inner: URL
  try {
    inner = new URL(url)
  } catch {
    return null
  }
  if (!['https:', 'http:', 'stremio:'].includes(inner.protocol)) return null
  if (inner.username || inner.password) return null
  return url
}

/** Primeiro link de addon válido entre os argumentos do processo. */
export function findAddonLink(argv: readonly string[]): string | null {
  for (const arg of argv) {
    if (!arg.toLowerCase().startsWith(`${ADDON_LINK_SCHEME}:`)) continue
    const url = parseAddonLink(arg)
    if (url) return url
  }
  return null
}
