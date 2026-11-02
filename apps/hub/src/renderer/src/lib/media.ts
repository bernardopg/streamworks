import { useSyncExternalStore } from 'react'

/** Celular: retrato abaixo do `sm` ou deitado (pouca altura). */
export const PHONE_QUERY = '(max-width: 639px), (max-height: 500px)'

/** Assina uma media query; sem `matchMedia` (testes antigos) responde `false`. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    listener => {
      const media = typeof window.matchMedia === 'function' ? window.matchMedia(query) : undefined
      if (!media?.addEventListener) return () => {}
      media.addEventListener('change', listener)
      return () => media.removeEventListener('change', listener)
    },
    () => typeof window.matchMedia === 'function' && Boolean(window.matchMedia(query)?.matches),
  )
}

/**
 * iPhone/iPad no Safari ou PWA. O iPadOS se apresenta como "Macintosh", então
 * a tela de toque desempata do Safari de Mac.
 */
export function isAppleMobile(nav: Pick<Navigator, 'userAgent' | 'maxTouchPoints'> = navigator): boolean {
  if (/iPhone|iPad|iPod/.test(nav.userAgent)) return true
  return /Macintosh/.test(nav.userAgent) && (nav.maxTouchPoints ?? 0) > 1
}
