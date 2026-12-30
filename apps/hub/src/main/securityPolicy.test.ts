import { describe, expect, it } from 'vitest'
import {
  contentSecurityPolicy,
  isAllowedPermission,
  IPC_UNTRUSTED_ORIGIN,
  isTrustedRendererUrl,
  secureWebPreferences,
  TRUSTED_IPC_CHANNELS,
} from './securityPolicy'

const trusted = {
  backendUrl: 'http://127.0.0.1:8472',
  rendererFileUrl: 'file:///opt/streamworks/out/renderer/index.html',
  devUrl: 'http://localhost:5173',
}

describe('securityPolicy', () => {
  it('mantém sandbox, isolamento e Node desabilitado', () => {
    expect(secureWebPreferences('/tmp/preload.cjs')).toEqual({
      preload: '/tmp/preload.cjs',
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: true,
      sandbox: true,
    })
  })

  it('aceita somente renderer local, PWA local e origem exata de desenvolvimento', () => {
    expect(isTrustedRendererUrl('http://127.0.0.1:8472/app/', trusted)).toBe(true)
    expect(isTrustedRendererUrl('file:///opt/streamworks/out/renderer/index.html', trusted)).toBe(true)
    expect(isTrustedRendererUrl('http://localhost:5173/library', trusted)).toBe(true)
    expect(isTrustedRendererUrl('https://example.com/app/', trusted)).toBe(false)
    expect(isTrustedRendererUrl('file:///etc/passwd', trusted)).toBe(false)
    expect(isTrustedRendererUrl('http://127.0.0.1:8472/api/state', trusted)).toBe(false)
  })

  it('mantém CSP de produção sem execução insegura e IPC sem wildcard', () => {
    const production = contentSecurityPolicy(false)
    expect(production).not.toContain("'unsafe-eval'")
    expect(production).not.toContain("script-src 'self' 'unsafe-inline'")
    expect(production).toContain("frame-ancestors 'none'")
    expect(contentSecurityPolicy(false, 'http://127.0.0.1:18472')).toMatch(/img-src 'self' http:\/\/127\.0\.0\.1:18472 .*connect-src 'self' http:\/\/127\.0\.0\.1:18472 /)
    expect(contentSecurityPolicy(true)).toContain("script-src 'self' 'unsafe-inline'")
    expect(TRUSTED_IPC_CHANNELS).toEqual([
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
    ])
    expect(IPC_UNTRUSTED_ORIGIN).toBe('ERR_IPC_UNTRUSTED_ORIGIN')
  })
})

describe('isAllowedPermission', () => {
  it('libera escrita sanitizada de clipboard para o renderer confiável', () => {
    expect(isAllowedPermission('clipboard-sanitized-write', 'http://127.0.0.1:8472/app/', trusted)).toBe(true)
    expect(isAllowedPermission('clipboard-sanitized-write', trusted.rendererFileUrl, trusted)).toBe(true)
  })

  it('nega leitura de clipboard e demais permissões', () => {
    for (const permission of ['clipboard-read', 'media', 'geolocation', 'notifications']) {
      expect(isAllowedPermission(permission, 'http://127.0.0.1:8472/app/', trusted)).toBe(false)
    }
  })

  it('nega clipboard para origem não confiável', () => {
    expect(isAllowedPermission('clipboard-sanitized-write', 'https://evil.test/app/', trusted)).toBe(false)
    expect(isAllowedPermission('clipboard-sanitized-write', 'http://127.0.0.1:8472/api/state', trusted)).toBe(false)
    expect(isAllowedPermission('clipboard-sanitized-write', '', trusted)).toBe(false)
  })
})
