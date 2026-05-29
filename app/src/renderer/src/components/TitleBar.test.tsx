import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Channel } from '@/types'
import TitleBar from './TitleBar'

const channel: Channel = {
  id: 'news',
  title: 'News 24',
  url: 'http://example.test/news.m3u8',
  logo: '',
  group: 'Notícias',
  source: 'test',
  quality: 'FHD',
  tvg_id: 'news',
}

describe('TitleBar', () => {
  it('mostra busca quando não há reprodução ativa', async () => {
    const user = userEvent.setup()
    const onSearch = vi.fn()

    render(<TitleBar onSearch={onSearch} />)

    await user.click(screen.getByRole('button', { name: /buscar canais/i }))
    expect(onSearch).toHaveBeenCalledTimes(1)
    expect(screen.getByText('127.0.0.1:8472')).toBeInTheDocument()
  })

  it('mostra o canal ao vivo no lugar da busca', () => {
    render(<TitleBar nowPlaying={channel} onSearch={vi.fn()} />)

    expect(screen.getByText('News 24')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /buscar canais/i })).not.toBeInTheDocument()
  })
})
