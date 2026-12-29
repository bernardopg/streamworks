export const IPC_UNTRUSTED_ORIGIN = 'ERR_IPC_UNTRUSTED_ORIGIN'

export const TRUSTED_IPC_CHANNELS = [
  'addon:take-link',
  'logs:clear',
  'logs:get',
  'mpv:check',
  'mpv:play',
  'shell:open',
  'stream:probe',
  'updates:request',
  'window:get-preferences',
  'window:set-minimize-to-tray',
  'window:minimize',
  'window:toggle-maximize',
  'window:close',
] as const

export interface TrustedRendererOptions {
  backendUrl: string
  rendererFileUrl: string
  devUrl?: string
}

export function isTrustedRendererUrl(
  rawUrl: string,
  options: TrustedRendererOptions,
): boolean {
  let candidate: URL
  try {
    candidate = new URL(rawUrl)
  } catch {
    return false
  }

  if (options.devUrl) {
    const dev = new URL(options.devUrl)
    if (candidate.origin === dev.origin) return true
  }

  const backend = new URL(options.backendUrl)
  if (
    candidate.origin === backend.origin
    && (candidate.pathname === '/app' || candidate.pathname.startsWith('/app/'))
  ) {
    return true
  }

  const renderer = new URL(options.rendererFileUrl)
  return candidate.protocol === 'file:' && candidate.pathname === renderer.pathname
}

/**
 * Único permission grant do app: escrita sanitizada no clipboard, exigida pelo
 * `navigator.clipboard.writeText` dos botões "copiar" (URL do canal, logs do
 * painel de debug). Sem isto o Chromium devolve NotAllowedError e a própria
 * UI não consegue copiar nada.
 *
 * `clipboard-read` continua negada — ler o clipboard do usuário não é
 * necessário para nenhuma funcionalidade e é o lado perigoso da API. O grant
 * também exige origem confiável: uma página remota carregada por engano no
 * renderer não herda a permissão.
 */
export function isAllowedPermission(
  permission: string,
  requesterUrl: string,
  options: TrustedRendererOptions,
): boolean {
  if (permission !== 'clipboard-sanitized-write') return false
  return isTrustedRendererUrl(requesterUrl, options)
}

export function secureWebPreferences(preload: string): {
  preload: string
  contextIsolation: true
  nodeIntegration: false
  webSecurity: true
  sandbox: true
} {
  return {
    preload,
    contextIsolation: true,
    nodeIntegration: false,
    webSecurity: true,
    sandbox: true,
  }
}

export function contentSecurityPolicy(development: boolean, backendUrl = 'http://127.0.0.1:8472'): string {
  const scriptPolicy = development
    ? "script-src 'self' 'unsafe-inline'"
    : "script-src 'self'"
  return [
    "default-src 'self'",
    scriptPolicy,
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' ${backendUrl} http://localhost:* https: data: blob:`,
    "media-src 'self' iptv: http: https: blob: data:",
    `connect-src 'self' ${backendUrl} http://localhost:* ws://localhost:* ws://127.0.0.1:* iptv: http: https: blob: data:`,
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'none'",
    "frame-src 'none'",
    "frame-ancestors 'none'",
  ].join('; ')
}
