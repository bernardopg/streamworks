import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { useHistory } from './useHistory'
import type { Channel } from '@/types'

function channel(id: string): Channel {
  return {
    id,
    title: `Canal ${id}`,
    url: `http://example.test/${id}.m3u8`,
    logo: '',
    group: 'Geral',
    source: 'test',
    quality: 'SD',
    tvg_id: id,
  }
}

describe('useHistory', () => {
  it('promove o canal reproduzido, remove duplicatas e limita em 20 itens', () => {
    const { result } = renderHook(() => useHistory())

    act(() => {
      for (let i = 1; i <= 21; i += 1) result.current.push(channel(String(i)))
    })

    expect(result.current.history).toHaveLength(20)
    expect(result.current.history[0].id).toBe('21')
    expect(result.current.history.at(-1)?.id).toBe('2')

    act(() => result.current.push(channel('10')))
    expect(result.current.history[0].id).toBe('10')
    expect(result.current.history.filter(c => c.id === '10')).toHaveLength(1)
  })

  it('remove canais e limpa o histórico persistido', () => {
    localStorage.setItem('iptv_history_v1', JSON.stringify([channel('a'), channel('b')]))

    const { result } = renderHook(() => useHistory())

    act(() => result.current.remove('a'))
    expect(result.current.history.map(c => c.id)).toEqual(['b'])

    act(() => result.current.clear())
    expect(result.current.history).toEqual([])
    expect(localStorage.getItem('iptv_history_v1')).toBe('[]')
  })
})
