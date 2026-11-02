import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Category, Channel, ChannelGroup } from '@/types'
import { channelToGroup } from '@/lib/groups'
import CategoryRow from './CategoryRow'
import { fetchChannelGroups } from '@/api/client'

vi.mock('@/api/client', () => ({
  apiProbe: vi.fn().mockResolvedValue({ ok: true }),
  fetchChannelGroups: vi.fn(),
}))

function channel(id: string, title = `Canal ${id}`): Channel {
  return {
    id,
    title,
    url: `http://example.test/${id}.m3u8`,
    logo: '',
    group: 'Geral',
    source: 'test',
    quality: 'HD',
    tvg_id: id,
  }
}

function group(id: string, title = `Canal ${id}`): ChannelGroup {
  return channelToGroup(channel(id, title))
}

describe('CategoryRow', () => {
  it('renderiza grupos iniciais e carrega mais itens da categoria', async () => {
    const user = userEvent.setup()
    const category: Category = { slug: 'esportes', title: 'Esportes', count: 3 }
    vi.mocked(fetchChannelGroups).mockResolvedValue({
      ok: true,
      total: 3,
      offset: 1,
      limit: 40,
      groups: [group('2', 'SporTV'), group('3', 'ESPN')],
    })

    render(<CategoryRow category={category} groups={[group('1', 'Bandsports')]} onPlay={vi.fn()} isActive />)

    expect(screen.getByRole('heading', { name: 'Esportes' })).toBeInTheDocument()
    expect(screen.getByText('1+')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Ver mais' }))

    await waitFor(() => expect(screen.getByText('SporTV')).toBeInTheDocument())
    expect(fetchChannelGroups).toHaveBeenCalledWith({ category: 'esportes', limit: 40, offset: 1 })
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ver mais' })).not.toBeInTheDocument()
  })

  it('não exibe paginação para categorias virtuais', () => {
    const category: Category = { slug: '__favorites__', title: 'Favoritos', count: 10 }

    render(<CategoryRow category={category} groups={[group('fav')]} onPlay={vi.fn()} isActive={false} />)

    expect(screen.getByRole('heading', { name: 'Favoritos' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ver mais' })).not.toBeInTheDocument()
  })
})
