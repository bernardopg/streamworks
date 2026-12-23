import { renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { lookupChannelGroups } from '@/api/client'
import type { Channel } from '@/types'
import { channelToGroup } from '@/lib/groups'
import type { FavoriteEntry } from '@/lib/library'
import { useFavoriteGroups } from './useFavoriteGroups'

vi.mock('@/api/client', () => ({ lookupChannelGroups: vi.fn() }))

function channel(id: string): Channel {
  return { id, title: `Canal ${id}`, url: `http://x/${id}`, logo: '', group: 'G', source: 's', quality: 'HD', tvg_id: id }
}

const entries: FavoriteEntry[] = [
  { key: 'v1', channel: channel('v1'), addedAt: 1 },
  { key: 'v2', channel: channel('v2'), addedAt: 1 },
  { key: 'sumiu', channel: channel('sumiu'), addedAt: 1 },
]

beforeEach(() => vi.mocked(lookupChannelGroups).mockReset())

describe('useFavoriteGroups', () => {
  it('usa a cópia guardada enquanto o backend não responde', () => {
    const { result } = renderHook(() => useFavoriteGroups(entries, false))
    expect(result.current.map(group => group.key)).toEqual(['v1', 'v2', 'sumiu'])
    expect(lookupChannelGroups).not.toHaveBeenCalled()
  })

  it('resolve grupos atuais, deduplica e avisa quem atualiza as chaves', async () => {
    const fresh = { ...channelToGroup(channel('novo')), key: 'GRUPO' }
    vi.mocked(lookupChannelGroups).mockResolvedValue({ v1: fresh, v2: fresh })
    const onResolved = vi.fn()
    const { result } = renderHook(() => useFavoriteGroups(entries, true, onResolved))
    await waitFor(() => expect(result.current.map(group => group.key)).toEqual(['GRUPO', 'sumiu']))
    expect(lookupChannelGroups).toHaveBeenCalledWith(['v1', 'v2', 'sumiu'])
    expect(onResolved).toHaveBeenCalledWith({ v1: fresh, v2: fresh })
  })

  it('favoritos do Brasil e dos EUA ficam separados e o antigo ganha a chave da edição', async () => {
    const group = (key: string, id: string, country: string) => ({ ...channelToGroup({ ...channel(id), country }), key })
    const br = group('ESPN', 'novo-br', 'BR')
    const us = group('ESPN@US', 'novo-us', 'US')
    vi.mocked(lookupChannelGroups).mockResolvedValue({ ESPN: br, 'ESPN@US': us })
    const saved: FavoriteEntry[] = [
      { key: 'ESPN', channel: { ...channel('velho-us'), country: 'US' }, addedAt: 1 },
      { key: 'ESPN2', channel: { ...channel('velho-2'), country: 'BR' }, addedAt: 1 },
    ]
    const onResolved = vi.fn()
    const { result } = renderHook(() => useFavoriteGroups(saved, true, onResolved))
    await waitFor(() => expect(result.current.map(item => item.key)).toEqual(['ESPN@US', 'ESPN2']))
    expect(lookupChannelGroups).toHaveBeenCalledWith(['ESPN', 'ESPN2', 'ESPN@US'])
    expect(onResolved).toHaveBeenCalledWith({ ESPN: us })
  })

  it('ignora falhas e respostas depois de desmontar', async () => {
    vi.mocked(lookupChannelGroups).mockRejectedValueOnce(new Error('offline'))
    const { result } = renderHook(() => useFavoriteGroups(entries, true))
    await waitFor(() => expect(lookupChannelGroups).toHaveBeenCalled())
    expect(result.current).toHaveLength(3)

    let resolve: (value: Record<string, never>) => void = () => {}
    vi.mocked(lookupChannelGroups).mockReturnValueOnce(new Promise(done => { resolve = done }))
    const onResolved = vi.fn()
    const view = renderHook(() => useFavoriteGroups(entries, true, onResolved))
    view.unmount()
    resolve({})
    await Promise.resolve()
    expect(onResolved).not.toHaveBeenCalled()
  })
})
