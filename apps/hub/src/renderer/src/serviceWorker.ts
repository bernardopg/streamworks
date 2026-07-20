type ServiceWorkerApi = Pick<ServiceWorkerContainer, 'getRegistrations' | 'register'>
type CacheApi = Pick<CacheStorage, 'delete' | 'keys'>

export interface ServiceWorkerEnvironment {
  protocol: string
  isSecureContext: boolean
  serviceWorker?: ServiceWorkerApi
  cacheStorage?: CacheApi
}

function browserEnvironment(): ServiceWorkerEnvironment {
  return {
    protocol: window.location.protocol,
    isSecureContext: window.isSecureContext,
    serviceWorker: 'serviceWorker' in navigator ? navigator.serviceWorker : undefined,
    cacheStorage: 'caches' in window ? window.caches : undefined,
  }
}

function isFileScope(scope: string): boolean {
  try {
    return new URL(scope).protocol === 'file:'
  } catch {
    return false
  }
}

export async function configureServiceWorker(
  environment: ServiceWorkerEnvironment = browserEnvironment(),
): Promise<void> {
  const { protocol, isSecureContext, serviceWorker, cacheStorage } = environment
  if (!serviceWorker) return

  if (isSecureContext && (protocol === 'http:' || protocol === 'https:')) {
    await serviceWorker.register('./sw.js', { scope: './' }).catch(() => undefined)
    return
  }

  if (protocol !== 'file:') return

  const registrations = await serviceWorker.getRegistrations().catch(() => [])
  await Promise.all(
    registrations
      .filter(registration => isFileScope(registration.scope))
      .map(registration => registration.unregister().catch(() => false)),
  )

  if (!cacheStorage) return
  const cacheNames = await cacheStorage.keys().catch(() => [])
  await Promise.all(
    cacheNames
      .filter(name => name.startsWith('streamworks-shell-'))
      .map(name => cacheStorage.delete(name).catch(() => false)),
  )
}
