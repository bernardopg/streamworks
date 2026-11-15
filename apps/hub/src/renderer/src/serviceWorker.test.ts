import { describe, expect, it, vi } from 'vitest'
import { configureServiceWorker, type ServiceWorkerEnvironment } from './serviceWorker'

function registration(scope: string) {
  return {
    scope,
    unregister: vi.fn().mockResolvedValue(true),
  } as unknown as ServiceWorkerRegistration
}

describe('configureServiceWorker', () => {
  it('registra a PWA somente em contexto web seguro', async () => {
    const register = vi.fn().mockResolvedValue(registration('https://hub.test/app/'))
    const getRegistrations = vi.fn()
    const environment: ServiceWorkerEnvironment = {
      protocol: 'https:',
      isSecureContext: true,
      serviceWorker: { register, getRegistrations },
    }

    await configureServiceWorker(environment)

    expect(register).toHaveBeenCalledWith('./sw.js', { scope: './' })
    expect(getRegistrations).not.toHaveBeenCalled()
  })

  it('não registra dentro do Electron', async () => {
    const register = vi.fn()
    const getRegistrations = vi.fn()

    await configureServiceWorker({
      protocol: 'http:',
      isSecureContext: true,
      embedded: true,
      serviceWorker: { register, getRegistrations },
    })

    expect(register).not.toHaveBeenCalled()
    expect(getRegistrations).not.toHaveBeenCalled()
  })

  it('não registra em file e remove somente legado do StreamWorks', async () => {
    const fileRegistration = registration('file:///opt/streamworks/out/renderer/')
    const webRegistration = registration('https://example.test/app/')
    const register = vi.fn()
    const getRegistrations = vi.fn().mockResolvedValue([fileRegistration, webRegistration])
    const keys = vi.fn().mockResolvedValue(['streamworks-shell-v1', 'unrelated-cache'])
    const deleteCache = vi.fn().mockResolvedValue(true)
    const environment: ServiceWorkerEnvironment = {
      protocol: 'file:',
      isSecureContext: true,
      serviceWorker: { register, getRegistrations },
      cacheStorage: { keys, delete: deleteCache },
    }

    await configureServiceWorker(environment)

    expect(register).not.toHaveBeenCalled()
    expect(fileRegistration.unregister).toHaveBeenCalledTimes(1)
    expect(webRegistration.unregister).not.toHaveBeenCalled()
    expect(deleteCache).toHaveBeenCalledWith('streamworks-shell-v1')
    expect(deleteCache).not.toHaveBeenCalledWith('unrelated-cache')
  })

  it('não registra HTTP quando o contexto não é seguro', async () => {
    const register = vi.fn()
    await configureServiceWorker({
      protocol: 'http:',
      isSecureContext: false,
      serviceWorker: { register, getRegistrations: vi.fn() },
    })

    expect(register).not.toHaveBeenCalled()
  })

  it('usa o ambiente do navegador por padrão e ignora protocolos não file', async () => {
    await expect(configureServiceWorker()).resolves.toBeUndefined()
    const getRegistrations = vi.fn()
    await configureServiceWorker({
      protocol: 'http:',
      isSecureContext: false,
      serviceWorker: { register: vi.fn(), getRegistrations },
    })
    expect(getRegistrations).not.toHaveBeenCalled()
  })

  it('em file: ignora escopo inválido e segue sem CacheStorage', async () => {
    const odd = registration('não é url')
    await configureServiceWorker({
      protocol: 'file:',
      isSecureContext: false,
      serviceWorker: { register: vi.fn(), getRegistrations: vi.fn().mockResolvedValue([odd]) },
    })
    expect(odd.unregister).not.toHaveBeenCalled()
  })
})
