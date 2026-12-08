import { afterEach, describe, expect, it, vi } from 'vitest'
import { ADDON_LINK_EVENT, addonUrlFromHash, installAddonHash, peekAddonLink, stashAddonLink, takeAddonLink } from './addonLink'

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

  it('segue sem sessionStorage (navegador que bloqueia o armazenamento)', () => {
    const spy = vi.spyOn(window, 'sessionStorage', 'get').mockImplementation(() => { throw new Error('bloqueado') })
    stashAddonLink(url)
    expect(peekAddonLink()).toBeNull()
    expect(takeAddonLink()).toBeNull()
    spy.mockRestore()
  })
})
