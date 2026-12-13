import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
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
  beforeEach(() => {
    window.electron = undefined
  })

  it('reserva a área do notch no iPhone', () => {
    // Sem isso o botão do menu fica sob o relógio no Safari/PWA (viewport-fit=cover).
    render(<TitleBar onToggleSidebar={() => {}} />)
    expect(screen.getByRole('banner')).toHaveClass('pt-safe', 'h-[calc(var(--titlebar-height)+var(--safe-top))]', 'squat:hidden')
  })

  it('mostra busca quando não há reprodução ativa', async () => {
    const user = userEvent.setup()
    const onSearch = vi.fn()

    render(<TitleBar onSearch={onSearch} />)

    await user.click(screen.getByRole('button', { name: /buscar canais/i }))
    expect(onSearch).toHaveBeenCalledTimes(1)
    // Sem window.electron (modo PWA) o chip mostra o host que serve a página.
    expect(screen.getByText(window.location.host)).toBeInTheDocument()
  })

  it('mantém a busca ao lado do canal ao vivo', () => {
    render(<TitleBar nowPlaying={channel} onSearch={vi.fn()} />)

    expect(screen.getByText('News 24')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /buscar canais/i })).toBeInTheDocument()
  })

  it('controla a janela pelos botões circulares do header desktop', async () => {
    const user = userEvent.setup()
    const windowMinimize = vi.fn().mockResolvedValue(undefined)
    const windowToggleMaximize = vi.fn().mockResolvedValue({ maximized: true })
    const windowClose = vi.fn().mockResolvedValue(undefined)
    window.electron = {
      windowMinimize,
      windowToggleMaximize,
      windowClose,
    } as Window['electron']

    render(<TitleBar />)
    await user.click(screen.getByRole('button', { name: /minimizar janela/i }))
    await user.click(screen.getByRole('button', { name: /maximizar janela/i }))
    await user.click(screen.getByRole('button', { name: /fechar janela/i }))

    expect(windowMinimize).toHaveBeenCalledOnce()
    expect(windowToggleMaximize).toHaveBeenCalledOnce()
    expect(windowClose).toHaveBeenCalledOnce()
  })
})
