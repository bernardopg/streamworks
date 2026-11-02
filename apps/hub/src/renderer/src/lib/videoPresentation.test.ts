import { afterEach, describe, expect, it, vi } from 'vitest'
import * as presentation from './videoPresentation'
import type { WebKitVideo } from './videoPresentation'

afterEach(() => {
  Object.defineProperty(document, 'pictureInPictureEnabled', { configurable: true, value: false })
  Object.defineProperty(document, 'fullscreenElement', { configurable: true, get: () => null })
})

describe('videoPresentation', () => {
  it('sem vídeo não faz nada', () => {
    expect(presentation.pipAvailable(null)).toBe(false)
    expect(presentation.inPictureInPicture(null)).toBe(false)
    presentation.togglePictureInPicture(null)
  })

  it('usa a API padrão quando existe', () => {
    Object.defineProperty(document, 'pictureInPictureEnabled', { configurable: true, value: true })
    const video = { requestPictureInPicture: vi.fn().mockResolvedValue({}) } as unknown as WebKitVideo
    expect(presentation.pipAvailable(video)).toBe(true)
    presentation.togglePictureInPicture(video)
    expect(video.requestPictureInPicture).toHaveBeenCalled()
  })

  it('cai no modo de apresentação do WebKit e em tela cheia do vídeo', () => {
    const video = {
      webkitSupportsPresentationMode: () => true,
      webkitSetPresentationMode: vi.fn(),
      webkitEnterFullscreen: vi.fn(),
      webkitPresentationMode: 'picture-in-picture',
    } as unknown as WebKitVideo
    expect(presentation.pipAvailable(video)).toBe(true)
    expect(presentation.inPictureInPicture(video)).toBe(true)
    presentation.togglePictureInPicture(video)
    expect(video.webkitSetPresentationMode).toHaveBeenCalledWith('inline')
    presentation.toggleFullscreen({} as HTMLElement, video)
    expect(video.webkitEnterFullscreen).toHaveBeenCalled()
    presentation.toggleFullscreen(null, null)
  })

  it('sai da tela cheia quando já está nela e usa o container quando pode', () => {
    const exit = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(document, 'exitFullscreen', { configurable: true, value: exit })
    Object.defineProperty(document, 'fullscreenElement', { configurable: true, get: () => document.body })
    presentation.toggleFullscreen(null, null)
    expect(exit).toHaveBeenCalled()
    Object.defineProperty(document, 'fullscreenElement', { configurable: true, get: () => null })
    const container = { requestFullscreen: vi.fn().mockResolvedValue(undefined) } as unknown as HTMLElement
    presentation.toggleFullscreen(container, null)
    expect(container.requestFullscreen).toHaveBeenCalled()
  })

  it('no app da Tela de Início do iOS não oferece PiP', () => {
    const nav = navigator as Navigator & { standalone?: boolean }
    expect(presentation.iosStandalone({ standalone: true } as Navigator)).toBe(true)
    expect(presentation.iosStandalone({} as Navigator)).toBe(false)
    Object.defineProperty(nav, 'standalone', { configurable: true, value: true })
    try {
      const video = { webkitSupportsPresentationMode: () => true } as unknown as WebKitVideo
      expect(presentation.pipAvailable(video)).toBe(false)
    } finally {
      delete (nav as { standalone?: boolean }).standalone
    }
  })

  it('no iOS prefere a tela cheia nativa do vídeo', () => {
    const video = { webkitEnterFullscreen: vi.fn() } as unknown as WebKitVideo
    const container = { requestFullscreen: vi.fn().mockResolvedValue(undefined) } as unknown as HTMLElement
    presentation.toggleFullscreen(container, video, { preferNative: true })
    expect(video.webkitEnterFullscreen).toHaveBeenCalled()
    expect(container.requestFullscreen).not.toHaveBeenCalled()
  })
})
