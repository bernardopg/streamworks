// Picture-in-Picture e tela cheia com o que cada navegador oferece.
//
// O iPhone não implementa a API padrão (`requestPictureInPicture` /
// `requestFullscreen` em elementos): só o modo de apresentação do WebKit no
// próprio <video>. O iPad e o Safari do Mac têm as duas; Chromium/Electron só
// a padrão. A ordem abaixo prefere a padrão e cai para a do WebKit.

type PresentationMode = 'inline' | 'picture-in-picture' | 'fullscreen'

export type WebKitVideo = HTMLVideoElement & {
  webkitSupportsPresentationMode?: (mode: PresentationMode) => boolean
  webkitSetPresentationMode?: (mode: PresentationMode) => void
  webkitPresentationMode?: PresentationMode
  webkitEnterFullscreen?: () => void
  webkitSupportsFullscreen?: boolean
}

/**
 * App da Tela de Início no iOS (`display: standalone`). O WebKit não expõe PiP
 * nesse modo: o botão não faz nada e o PiP automático nunca acontece
 * (https://bugs.webkit.org/show_bug.cgi?id=303885). Só a aba do Safari tem.
 */
export function iosStandalone(nav: Navigator & { standalone?: boolean } = navigator): boolean {
  // `navigator.standalone` só existe no Safari do iPhone/iPad.
  return nav.standalone === true
}

function standardPip(): boolean {
  return typeof document !== 'undefined' && Boolean(document.pictureInPictureEnabled)
}

export function pipAvailable(video: WebKitVideo | null): boolean {
  if (!video || iosStandalone()) return false
  if (standardPip() && typeof video.requestPictureInPicture === 'function') return true
  return Boolean(video.webkitSupportsPresentationMode?.('picture-in-picture'))
}

export function inPictureInPicture(video: WebKitVideo | null): boolean {
  if (!video) return false
  return document.pictureInPictureElement === video || video.webkitPresentationMode === 'picture-in-picture'
}

export function togglePictureInPicture(video: WebKitVideo | null): void {
  if (!video) return
  const active = inPictureInPicture(video)
  if (standardPip() && typeof video.requestPictureInPicture === 'function') {
    if (active) void document.exitPictureInPicture().catch(() => {})
    else void video.requestPictureInPicture().catch(() => {})
    return
  }
  video.webkitSetPresentationMode?.(active ? 'inline' : 'picture-in-picture')
}

/** Eventos que avisam entrada/saída do PiP nos dois modelos. */
export const PIP_EVENTS = ['enterpictureinpicture', 'leavepictureinpicture', 'webkitpresentationmodechanged'] as const

/**
 * Tela cheia. No iPhone e no iPad vai para o player nativo do iOS: é a partir
 * dele que o iOS entra sozinho em PiP quando o usuário sai do app — em tela
 * cheia "web" (container) ou inline isso não acontece. Fora do iOS, o
 * container, que mantém os controles do app.
 */
export function toggleFullscreen(
  container: HTMLElement | null,
  video: WebKitVideo | null,
  { preferNative = false }: { preferNative?: boolean } = {},
): void {
  if (document.fullscreenElement) {
    void document.exitFullscreen().catch(() => {})
    return
  }
  if (preferNative && video?.webkitEnterFullscreen) {
    video.webkitEnterFullscreen()
    return
  }
  if (container && typeof container.requestFullscreen === 'function') {
    void container.requestFullscreen().catch(() => {})
    return
  }
  if (video?.webkitEnterFullscreen) video.webkitEnterFullscreen()
}
