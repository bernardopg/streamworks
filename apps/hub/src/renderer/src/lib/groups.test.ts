import { readFileSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import type { FavoriteEntry } from './library'
import { channelToGroup, favoriteLookupKeys, guideEdition, resolveFavorite, serverCardCount, splitByCountry, splitPage } from './groups'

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

/** Resumo legível: chave → ids das fontes do card. */
const shape = (groups: ChannelGroup[]) => Object.fromEntries(groups.map(group => [group.key, group.variants.map(item => item.id)]))

const mixed = card('ESPN', [
  variant('br1', 'BR', { quality: 'FHD', logo_candidates: ['logo'] }), variant('br2', 'BR'), variant('sem', ''),
  variant('us1', 'US', { quality: 'SD' }), variant('us2', 'us', { quality: '4K' }), variant('ar1', 'AR'),
], { logo_candidates: ['logo'] })

function favorite(key: string, channel: Partial<Channel>): FavoriteEntry {
  return { key, addedAt: 1, channel: { ...variant('antiga'), ...channel } }
}

describe('splitByCountry', () => {
  it('separa o card misto com as chaves do servidor novo e nenhuma fonte cruza de país', () => {
    const editions = splitByCountry(mixed)
    expect(shape(editions)).toEqual({ ESPN: ['br1', 'br2'], 'ESPN@ZZ': ['sem'], 'ESPN@US': ['us1', 'us2'], 'ESPN@AR': ['ar1'] })
    const us = editions[2]
    expect(us).toMatchObject({ country: 'US', quality: '4K', qualities: ['4K', 'SD'], variant_count: 2, primary: { id: 'us1', logo_candidates: ['logo'] } })
    expect(us.variants[0]).toBe(us.primary)
  })

  it('sem Brasil no card, a fonte sem país fica com a chave sem sufixo', () => {
    expect(shape(splitByCountry(card('ESPN', [variant('sem', ''), variant('us', 'US')])))).toEqual({ ESPN: ['sem'], 'ESPN@US': ['us'] })
  })

  it('card de um país só volta intacto, sem sufixo repetido', () => {
    for (const group of [card('ESPN', [variant('br', 'BR')]), card('ESPN@US', [variant('us', 'US'), variant('us2', 'US')]), card('ESPN@ZZ', [variant('sem', '')]), card('X', [variant('a')])]) {
      expect(splitByCountry(group)).toEqual([group])
    }
    expect(Object.keys(shape(splitByCountry(card('ESPN@US', [variant('us', 'US'), variant('ar', 'AR')]))))).toEqual(['ESPN@US', 'ESPN@AR'])
  })

  it('usa o país do catálogo quando a fonte não traz o campo', () => {
    const group = card('ESPN', [variant('br', undefined, { catalog: { country: 'br' } }), variant('us', undefined, { catalog: { country: 'us' } })])
    expect(shape(splitByCountry(group))).toEqual({ ESPN: ['br'], 'ESPN@US': ['us'] })
  })
})

describe('splitPage e serverCardCount', () => {
  it('conta ESPN e ESPN@US do servidor novo como dois cards e o misto como um', () => {
    expect(serverCardCount(splitPage([card('ESPN', [variant('br', 'BR')]), card('ESPN@US', [variant('us', 'US')])]))).toBe(2)
    expect(serverCardCount(splitPage([mixed]))).toBe(1)
  })

  it('filtro de país deixa só a edição pedida', () => {
    expect(shape(splitPage([mixed], { country: 'us' }))).toEqual({ 'ESPN@US': ['us1', 'us2'] })
    expect(shape(splitPage([mixed], { country: '__unknown__' }))).toEqual({ 'ESPN@ZZ': ['sem'] })
  })

  it('aba Português mostra só BR e PT, ou o card inteiro se nenhum casa', () => {
    expect(shape(splitPage([mixed], { category: 'portugues' }))).toEqual({ ESPN: ['br1', 'br2'] })
    const foreign = card('X', [variant('us', 'US'), variant('ar', 'AR')])
    expect(splitPage([foreign], { category: 'portugues' })).toHaveLength(2)
  })
})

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

  it('servidor antigo: a chave com sufixo é achada dentro do card misto', () => {
    const found = { ESPN: mixed }
    expect(resolveFavorite(favorite('ESPN@US', {}), found)?.primary.id).toBe('us1')
    expect(resolveFavorite(favorite('ESPN@ZZ', {}), found)?.primary.id).toBe('sem')
    expect(resolveFavorite(favorite('ESPN@US', {}), { ESPN: card('ESPN', [variant('us', 'US')]) })?.primary.id).toBe('us')
    expect(resolveFavorite({ ...favorite('us2', {}), key: 'us2' }, { us2: mixed })?.key).toBe('ESPN@US')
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

describe('guideEdition e channelToGroup', () => {
  it('programa fica na edição da primeira fonte com guia', () => {
    expect(guideEdition(card('ESPN', [variant('br', 'BR'), variant('us', 'US', { tvg_id: 'espn.us' })])).key).toBe('ESPN@US')
    expect(guideEdition(card('ESPN', [variant('br', 'BR'), variant('us', 'US')])).key).toBe('ESPN')
  })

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

it('separa o card legado nas mesmas edições do catálogo Python e Android', () => {
  const editions = fixture.find(item => item.name === 'edições')!
  const legacy = card('CANALAZUL', editions.channels.map(({ id, country }) => variant(id, country)))
  expect(shape(splitPage([legacy]))).toEqual(editions.cards.noticias)
})
