import { readFileSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import type { FavoriteEntry } from './library'
import { channelToGroup, favoriteLookupKeys, resolveFavorite } from './groups'

function variant(id: string, country?: string, over: Partial<ChannelVariant> = {}): ChannelVariant {
  return {
    id, title: 'ESPN', url: `https://stream.test/${id}.m3u8`, logo: '', group: 'Esportes', source: 'teste',
    quality: 'HD', tvg_id: '', label: id, ...(country === undefined ? {} : { country }), ...over,
  }
}

function card(key: string, variants: ChannelVariant[], over: Partial<ChannelGroup> = {}): ChannelGroup {
  return {
    key, display_name: 'ESPN', brand: 'ESPN', logo: '', group: 'Esportes', quality: 'HD', qualities: ['HD'],
    country: variants[0].country, variant_count: variants.length, primary: variants[0], variants, ...over,
  }
}

function favorite(key: string, channel: Partial<Channel>): FavoriteEntry {
  return { key, addedAt: 1, channel: { ...variant('antiga'), ...channel } }
}

describe('favoritos por edição', () => {
  const br = card('ESPN', [variant('br', 'BR')])
  const us = card('ESPN@US', [variant('us', 'US')])
  const unknown = card('ESPN@ZZ', [variant('sem', '')])

  it('pede a chave exata primeiro e só depois as de compatibilidade', () => {
    expect(favoriteLookupKeys([
      favorite('ESPN@US', { country: 'US' }), favorite('ESPN', { country: 'US' }), favorite('ESPN', { country: '' }),
      favorite('ESPN', { country: 'BR' }), favorite('ESPN', {}), favorite('antiga', { country: 'US' }),
    ])).toEqual(['ESPN@US', 'ESPN', 'ESPN', 'ESPN', 'ESPN', 'antiga', 'ESPN', 'ESPN@US', 'ESPN@ZZ'])
  })

  it('servidor novo: cada favorito acha a própria edição', () => {
    const found = { ESPN: br, 'ESPN@US': us, 'ESPN@ZZ': unknown }
    expect(resolveFavorite(favorite('ESPN@US', {}), found)).toBe(us)
    expect(resolveFavorite(favorite('ESPN', { country: 'BR' }), found)).toBe(br)
    expect(resolveFavorite(favorite('ESPN', {}), found)).toBe(br)
    // Gravados com a chave única, antes da separação.
    expect(resolveFavorite(favorite('ESPN', { country: 'US' }), found)).toBe(us)
    expect(resolveFavorite(favorite('ESPN', { country: '' }), found)).toBe(unknown)
  })

  it('favorito por id de fonte acha o card que a contém', () => {
    expect(resolveFavorite({ ...favorite('us', {}), key: 'us' }, { us })).toBe(us)
  })

  it('edição fora do catálogo não vira a de outro país', () => {
    expect(resolveFavorite(favorite('ESPN@US', {}), { ESPN: br })).toBeUndefined()
    expect(resolveFavorite(favorite('ESPN', { country: 'US' }), { ESPN: br })).toBeUndefined()
    expect(resolveFavorite(favorite('ESPN', { country: 'BR' }), { ESPN: us })).toBeUndefined()
    expect(resolveFavorite(favorite('ESPN', {}), {})).toBeUndefined()
  })

  it('favorito sem país guardado segue o único card da chave', () => {
    expect(resolveFavorite(favorite('ESPN', {}), { ESPN: us })).toBe(us)
    const released = card('ESPN', [variant('sem', '')])
    expect(resolveFavorite(favorite('ESPN', { country: 'BR' }), { ESPN: released })).toBeUndefined()
    expect(resolveFavorite(favorite('ESPN', { country: '' }), { ESPN: br })).toBeUndefined()
    expect(resolveFavorite(favorite('ESPN@ZZ', {}), { ESPN: br })).toBeUndefined()
    expect(resolveFavorite(favorite('ESPN@ZZ', {}), { ESPN: released })).toBe(released)
  })
})

describe('channelToGroup', () => {
  it('canal avulso mantém o país da fonte', () => {
    expect(channelToGroup(variant('us', 'US')).country).toBe('US')
    expect(channelToGroup(variant('x', undefined, { catalog: { country: 'br' } })).country).toBe('BR')
  })
})

const fixture = JSON.parse(
  readFileSync(path.resolve(__dirname, '../../../../../../tests/fixtures/catalog_parity.json'), 'utf-8'),
).catalogs as {
  name: string
  channels: { id: string; country: string }[]
  cards: Record<string, Record<string, string[]>>
}[]

it('o favorito antigo, sem país na chave, acha a edição que o servidor separou', () => {
  const editions = fixture.find(item => item.name === 'edições')!
  const countries = new Map(editions.channels.map(({ id, country }) => [id, country]))
  const cards = Object.entries(editions.cards.noticias)
  expect(cards.length).toBeGreaterThan(1)
  const found = Object.fromEntries(cards.map(([key, ids]) => [key, card(key, ids.map(id => variant(id, countries.get(id))))]))
  for (const [key, ids] of cards) {
    const saved = favorite('CANALAZUL', { id: ids[0], country: countries.get(ids[0]) })
    expect(resolveFavorite(saved, found)?.key).toBe(key)
  }
})
