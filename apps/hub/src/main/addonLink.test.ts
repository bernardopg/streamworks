import { describe, expect, it } from 'vitest'
import { findAddonLink, parseAddonLink } from './addonLink'

const manifest = 'https://addon.exemplo.invalid/cfg/manifest.json'
const link = (url: string) => `streamworks://addon?url=${encodeURIComponent(url)}`

describe('parseAddonLink', () => {
  it('extrai a URL do addon do link', () => {
    expect(parseAddonLink(link(manifest))).toBe(manifest)
    expect(parseAddonLink(`streamworks:addon?url=${encodeURIComponent(manifest)}`)).toBe(manifest)
    expect(parseAddonLink(`streamworks://addon/?url=${encodeURIComponent(manifest)}`)).toBe(manifest)
    expect(parseAddonLink(link('stremio://addon.exemplo.invalid/manifest.json'))).toBe('stremio://addon.exemplo.invalid/manifest.json')
  })

  it('recusa link de outro esquema, outra ação ou URL perigosa', () => {
    expect(parseAddonLink(`https://addon?url=${encodeURIComponent(manifest)}`)).toBeNull()
    expect(parseAddonLink(`streamworks://play?url=${encodeURIComponent(manifest)}`)).toBeNull()
    expect(parseAddonLink('streamworks://addon')).toBeNull()
    expect(parseAddonLink(link('javascript:alert(1)'))).toBeNull()
    expect(parseAddonLink(link('file:///etc/passwd'))).toBeNull()
    expect(parseAddonLink(link('https://eu:senha@addon.exemplo.invalid/manifest.json'))).toBeNull()
    expect(parseAddonLink(link('não é url'))).toBeNull()
    expect(parseAddonLink(link(`https://addon.exemplo.invalid/${'a'.repeat(4100)}`))).toBeNull()
    expect(parseAddonLink('streamworks://%%')).toBeNull()
    expect(parseAddonLink(undefined as unknown as string)).toBeNull()
  })
})

describe('findAddonLink', () => {
  it('acha o link entre os argumentos do processo', () => {
    expect(findAddonLink(['/usr/bin/streamworks-hub', '--no-sandbox', link(manifest)])).toBe(manifest)
    expect(findAddonLink(['streamworks-hub', 'streamworks://play', link(manifest)])).toBe(manifest)
    expect(findAddonLink(['streamworks-hub', '.'])).toBeNull()
  })
})
