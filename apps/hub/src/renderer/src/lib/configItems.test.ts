import { describe, expect, it } from 'vitest'
import type { ConfigItem } from '@/api/client'
import { KIND_SPECS, filterItems, formatDate, itemDate, itemLabel, maskErrors, sortItems, validateFields } from './configItems'

const item = (over: Partial<ConfigItem>): ConfigItem => ({
  id: 'x', line: 1, state: 'active', reason: '', state_date: '', auto: false, updated_at: '', updated_by: '', ...over,
})

const items = [
  item({ id: 'br-pluto', name: 'br-pluto', group: 'country/br/fast', notes: 'Pluto TV', stats: { success_rate: 40 }, state_date: '2026-09-04' }),
  item({ id: 'br-ação', name: 'br-ação', state: 'quarantine', reason: '2% valido', stats: { success_rate: 90 }, updated_at: '2026-12-01T10:00:00+00:00' }),
  item({ id: 'zz-sem-run', name: 'zz-sem-run', state: 'disabled' }),
]

describe('configItems', () => {
  it('filtra por estado e por termos sem acento', () => {
    expect(filterItems(items, '', 'quarantine').map(i => i.id)).toEqual(['br-ação'])
    expect(filterItems(items, 'acao', '').map(i => i.id)).toEqual(['br-ação'])
    expect(filterItems(items, 'pluto fast', '').map(i => i.id)).toEqual(['br-pluto'])
    expect(filterItems(items, 'nada', '')).toEqual([])
  })

  it('ordena por nome, taxa (sem run no fim) e data', () => {
    expect(sortItems('sources', items, 'file')).toBe(items)
    expect(sortItems('sources', items, 'name').map(i => i.id)).toEqual(['br-ação', 'br-pluto', 'zz-sem-run'])
    expect(sortItems('sources', items, 'rate').map(i => i.id)).toEqual(['br-ação', 'br-pluto', 'zz-sem-run'])
    expect(sortItems('sources', items, 'date').map(i => i.id)).toEqual(['br-ação', 'br-pluto', 'zz-sem-run'])
  })

  it('usa a mudança pela UI antes da data da nota e formata em pt-BR', () => {
    expect(itemDate(items[1])).toBe('2026-12-01')
    expect(itemDate(items[0])).toBe('2026-09-04')
    expect(formatDate('2026-09-04')).toBe('04/09/2026')
    expect(formatDate('')).toBe('')
    expect(itemLabel('blocked_hosts', item({ id: 'h', host: 'cdn.x.tv' }))).toBe('cdn.x.tv')
    expect(itemLabel('filters', item({ id: 'so-id' }))).toBe('so-id')
  })

  it('valida fontes como o backend', () => {
    expect(validateFields('sources', { name: 'ok-1', url: 'https://a.b/c.m3u', group: 'country/br/x', notes: '' })).toEqual({})
    const bad = validateFields('sources', { name: 'com espaço', url: 'ftp://x', group: 'a b', notes: 'a|b' })
    expect(Object.keys(bad).sort()).toEqual(['group', 'name', 'notes', 'url'])
    expect(validateFields('sources', { name: 'ok', url: 'https://github.com/a/b/blob/main/x.m3u' }).url).toContain('raw')
    // Host exato: domínio parecido ou citado no caminho não é a página do GitHub.
    expect(validateFields('sources', { name: 'ok', url: 'https://github.com.exemplo.net/a/blob/x.m3u' })).toEqual({})
    expect(validateFields('sources', { name: 'ok', url: 'https://exemplo.net/github.com/a/blob/x.m3u' })).toEqual({})
  })

  it('aceita a máscara só como veio do servidor', () => {
    const original = { url: 'https://***@a.b/c?k=***', notes: '' }
    expect(validateFields('sources', { name: 'ok', url: original.url })).toEqual({})
    expect(maskErrors({ url: ` ${original.url} `, notes: '*** nota' }, original)).toEqual({})
    expect(Object.keys(maskErrors({ url: 'https://***@outro.b/c?k=***' }, original))).toEqual(['url'])
    expect(Object.keys(maskErrors({ mirror: 'https://a.b/?k=***' }, original))).toEqual(['mirror'])
    expect(maskErrors({ url: 'https://u:nova@a.b/c' }, original)).toEqual({})
  })

  it('valida hosts e filtros', () => {
    expect(validateFields('blocked_hosts', { host: 'https://cdn.exemplo.com:8080/x' })).toEqual({})
    expect(validateFields('blocked_hosts', { host: 'sem ponto' }).host).toBeTruthy()
    expect(validateFields('filters', { pattern: 'test\\s*stream' })).toEqual({})
    expect(validateFields('filters', { pattern: '' }).pattern).toContain('vazia')
    expect(validateFields('filters', { pattern: '#x' }).pattern).toContain('#')
    expect(validateFields('filters', { pattern: '(aberto' }).pattern).toContain('inválida')
  })

  it('declara estado padrão e campo principal de cada tipo', () => {
    for (const spec of Object.values(KIND_SPECS)) {
      expect(spec.states[spec.defaultState]).toBeDefined()
      expect(spec.fields.some(f => f.key === spec.primary && f.required)).toBe(true)
    }
  })
})
