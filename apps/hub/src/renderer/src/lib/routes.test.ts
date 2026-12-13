import { describe, expect, it } from 'vitest'
import { OPERATIONS_TABS, parseRoute, routeHash } from './routes'

describe('rotas do Hub', () => {
  it('cada página de sistema volta para ela mesma ao recarregar', () => {
    for (const slug of ['__debug__', '__settings__', '__profile__', '__playlists__', '__cinema__', '__hub__']) {
      expect(parseRoute(routeHash(slug)).slug).toBe(slug)
    }
  })

  it('cada aba de Operações tem URL própria', () => {
    for (const tab of OPERATIONS_TABS) {
      expect(parseRoute(routeHash('__operations__', tab))).toEqual({ slug: '__operations__', tab })
    }
    expect(routeHash('__operations__')).toBe('#/operations')
    expect(routeHash('__operations__', 'kodi')).toBe('#/operations/kodi')
  })

  it('mantém os links antigos funcionando', () => {
    expect(parseRoute('#/operations/stats')).toEqual({ slug: '__operations__', tab: 'stats' })
    expect(routeHash('__stats__')).toBe('#/operations/stats')
    expect(parseRoute('#/operations/inexistente')).toEqual({ slug: '__operations__', tab: 'overview' })
  })

  it('categorias ao vivo e rotas desconhecidas', () => {
    expect(parseRoute('#/live/esportes').slug).toBe('esportes')
    // Sem categoria, o Ao vivo é a página do guia.
    expect(parseRoute('#/live').slug).toBe('__live__')
    expect(routeHash('__live__')).toBe('#/live')
    expect(parseRoute('#/live/destaque').slug).toBe('destaque')
    expect(parseRoute(routeHash('filmes series')).slug).toBe('filmes series')
    expect(parseRoute('').slug).toBe('__hub__')
    expect(parseRoute('#/qualquer').slug).toBe('__hub__')
  })
})
