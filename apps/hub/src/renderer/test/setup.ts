import '@testing-library/jest-dom/vitest'
import { configure } from '@testing-library/react'
import { vi, beforeEach } from 'vitest'

// O runner do CI divide a máquina com o pipeline de produção; com carga alta,
// o waitFor/findBy padrão de 1 s estourava antes do React terminar de renderar
// (ex.: Hero.test.tsx no MR !76). 5 s cabe folgado no testTimeout de 15 s.
configure({ asyncUtilTimeout: 5_000 })

// jsdom não implementa estes — players e scroll dependem deles.
Object.defineProperty(window.HTMLMediaElement.prototype, 'play', {
  configurable: true,
  value: vi.fn().mockResolvedValue(undefined),
})
Object.defineProperty(window.HTMLMediaElement.prototype, 'pause', {
  configurable: true,
  value: vi.fn(),
})
Object.defineProperty(window.HTMLMediaElement.prototype, 'load', {
  configurable: true,
  value: vi.fn(),
})

if (!('clipboard' in navigator)) {
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText: vi.fn().mockResolvedValue(undefined) },
  })
}

Object.defineProperty(window, 'matchMedia', {
  configurable: true,
  value: vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
})

Object.defineProperty(window, 'requestAnimationFrame', {
  configurable: true,
  writable: true,
  value: (callback: FrameRequestCallback) => window.setTimeout(() => callback(performance.now()), 0),
})

Object.defineProperty(window, 'cancelAnimationFrame', {
  configurable: true,
  writable: true,
  value: (id: number) => window.clearTimeout(id),
})

Object.defineProperty(window.HTMLElement.prototype, 'scrollIntoView', {
  configurable: true,
  value: vi.fn(),
})

Object.defineProperty(window.HTMLElement.prototype, 'scrollTo', {
  configurable: true,
  value: vi.fn(),
})

Object.defineProperty(window.HTMLElement.prototype, 'scrollBy', {
  configurable: true,
  value: vi.fn(),
})

beforeEach(() => {
  localStorage.clear()
})
