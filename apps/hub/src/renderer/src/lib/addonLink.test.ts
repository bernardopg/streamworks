import { afterEach, describe, expect, it, vi } from 'vitest'
import { ADDON_LINK_EVENT, addonUrlFromHash, installAddonHash, peekAddonLink, peekTvCode, stashAddonLink, stashTvCode, takeAddonLink, takeTvCode, tvCodeFromHash } from './addonLink'

const url = 'https://addon.exemplo.invalid/cfg/manifest.json'

describe('addonLink', () => {
  afterEach(() => sessionStorage.clear())

  it('monta e lê a rota de instalação', () => {
    const hash = installAddonHash(url)
    expect(hash).toBe(`#/install-addon/${encodeURIComponent(url)}`)
    expect(addonUrlFromHash(hash)).toBe(url)
    expect(addonUrlFromHash('#/operations/settings')).toBeNull()
    expect(addonUrlFromHash('#/install-addon/')).toBeNull()
    expect(addonUrlFromHash('#/install-addon/%E0%A4%A')).toBeNull()
    expect(addonUrlFromHash(installAddonHash('a'.repeat(4097)))).toBeNull()
  })

  it('guarda o link até a tela de addons pegar, e avisa quem já está aberto', () => {
    const seen = vi.fn()
    window.addEventListener(ADDON_LINK_EVENT, seen)
    stashAddonLink(url)
    window.removeEventListener(ADDON_LINK_EVENT, seen)
    expect(seen).toHaveBeenCalledTimes(1)
    expect(peekAddonLink()).toBe(url)
    expect(takeAddonLink()).toBe(url)
    expect(takeAddonLink()).toBeNull()
  })

  it('lê o código do QR da TV e o entrega uma vez', () => {
    expect(tvCodeFromHash('#/addon-code/ktr-4x9')).toBe('KTR4X9')
    expect(tvCodeFromHash('#/addon-code/KTR4X')).toBeNull()
    expect(tvCodeFromHash('#/addon-code/%3Cb%3E')).toBeNull()
    expect(tvCodeFromHash('#/addons')).toBeNull()
    stashTvCode('KTR4X9')
    expect(peekTvCode()).toBe('KTR4X9')
    expect(takeTvCode()).toBe('KTR4X9')
    expect(takeTvCode()).toBeNull()
  })

  it('segue sem sessionStorage (navegador que bloqueia o armazenamento)', () => {
    const spy = vi.spyOn(window, 'sessionStorage', 'get').mockImplementation(() => { throw new Error('bloqueado') })
    stashAddonLink(url)
    expect(peekAddonLink()).toBeNull()
    expect(takeAddonLink()).toBeNull()
    stashTvCode('KTR4X9')
    expect(takeTvCode()).toBeNull()
    spy.mockRestore()
  })
})
