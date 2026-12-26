// Só falhas mudam a decisão. Sucesso é o padrão, sem HEAD extra nem URL
// (que pode conter senha) no cache. CORS do MSE não vale para <img>/<video>.
type Transport = 'mse' | 'native' | 'logo' | 'probe'
const blocked = new Map<string, number>()
const TTL = 5 * 60_000

export function forceProxy(): boolean {
  try { return localStorage.getItem('iptv_force_proxy') === '1' }
  catch { return true }
}

export function canOpenDirect(url: string, transport: Transport): boolean {
  if (window.electron || !/^https:\/\//i.test(url) || forceProxy()) return false
  try {
    const parsed = new URL(url)
    if (parsed.username || parsed.password) return false
    return (blocked.get(transport + parsed.origin) ?? 0) <= Date.now()
  } catch { return false }
}

export function rememberBlock(url: string, transport: Transport): void {
  const key = transport + new URL(url).origin
  blocked.delete(key)
  blocked.set(key, Date.now() + TTL)
  if (blocked.size > 128) blocked.delete(blocked.keys().next().value!)
}

// XHR (hls.js/dash.js) e <video> não aceitam referrerPolicy por pedido.
// A política fica até sair da página, inclusive nas recargas da playlist.
export function omitMediaReferrer(): void {
  if (window.electron || document.head.querySelector('meta[name="referrer"][content="no-referrer"]')) return
  const policy = document.createElement('meta')
  policy.name = 'referrer'
  policy.content = 'no-referrer'
  document.head.append(policy)
}

/** Isola os cartões entre testes. */
export function clearLogoBlocks(): void {
  for (const key of blocked.keys()) if (key.startsWith('logo')) blocked.delete(key)
}
