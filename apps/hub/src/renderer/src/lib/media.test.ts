import { renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { isAppleMobile, useMediaQuery } from './media'

const original = window.matchMedia

afterEach(() => {
  Object.defineProperty(window, 'matchMedia', { configurable: true, value: original })
})

describe('media', () => {
  it('assina a media query e tolera ambientes sem matchMedia', () => {
    const add = vi.fn()
    const remove = vi.fn()
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: () => ({ matches: true, addEventListener: add, removeEventListener: remove }),
    })
    const { result, unmount } = renderHook(() => useMediaQuery('(hover: none)'))
    expect(result.current).toBe(true)
    unmount()
    expect(add).toHaveBeenCalled()
    expect(remove).toHaveBeenCalled()

    Object.defineProperty(window, 'matchMedia', { configurable: true, value: () => undefined })
    expect(renderHook(() => useMediaQuery('(x)')).result.current).toBe(false)
    Object.defineProperty(window, 'matchMedia', { configurable: true, value: undefined })
    expect(renderHook(() => useMediaQuery('(x)')).result.current).toBe(false)
  })

  it('reconhece iPhone, iPad (que se diz Mac) e descarta Mac e Android', () => {
    expect(isAppleMobile({ userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_6)', maxTouchPoints: 5 })).toBe(true)
    expect(isAppleMobile({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', maxTouchPoints: 5 })).toBe(true)
    expect(isAppleMobile({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', maxTouchPoints: 0 })).toBe(false)
    expect(isAppleMobile({ userAgent: 'Mozilla/5.0 (Linux; Android 15)', maxTouchPoints: 5 })).toBe(false)
    expect(typeof isAppleMobile()).toBe('boolean')
  })
})
