import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { channelToGroup } from '@/lib/groups'
import type { Channel } from '@/types'
import { makeAppContext } from '../../test/appContext'
import HubPanel, { VERSION } from './HubPanel'

vi.mock('@/api/client', () => ({
  apiProbe: vi.fn().mockResolvedValue({ ok: true }),
  fetchChannelGroups: vi.fn(),
  fetchGuide: vi.fn().mockResolvedValue({ ok: true, ready: true, guide: {} }),
  apiBase: () => '',
}))

function channel(id: string, title: string, extra: Partial<Channel> = {}): Channel {
  return { id, title, url: `http://x/${id}`, logo: '', group: 'Geral', source: 's', quality: 'HD', tvg_id: id, ...extra }
}

function renderHub(props: Partial<React.ComponentProps<typeof HubPanel>> = {}) {
  return render(
    <AppContext.Provider value={makeAppContext()}>
      <HubPanel
        backendReady
        backendState={{ ok: true, mpv: { running: false, socket: '' }, dashboard: '', hls_proxy: true, web_app: true }}
        onNavigate={() => {}}
        {...props}
      />
    </AppContext.Provider>,
  )
}

afterEach(() => {
  window.electron = undefined
})

describe('HubPanel', () => {
  it('sem histórico mostra boas-vindas e a faixa de plataformas', () => {
    renderHub()
    expect(screen.getByRole('heading', { name: 'Bem-vindo ao StreamWorks' })).toBeInTheDocument()
    expect(screen.getByText('Nada assistido ainda')).toBeInTheDocument()
    for (const name of ['TV & Desktop', 'Web & iOS', 'Android & TV', 'Operações & CLI']) {
      expect(screen.getByText(name)).toBeInTheDocument()
    }
    expect(screen.getByText(`v${VERSION}`)).toBeInTheDocument()
    expect(screen.getByText(/Backend pronto/)).toBeInTheDocument()
    expect(screen.getByText(/PWA disponível/)).toBeInTheDocument()
  })

  it('mostra continuar assistindo, recentes e favoritos', () => {
    const onPlay = vi.fn()
    const movie = channel('m1', 'Filme', { logo: 'http://img/m1.jpg', catalog: { kind: 'movie' } })
    const live = channel('c1', 'Canal Recente')
    const favorite = channelToGroup(channel('f1', 'Canal Favorito'))
    renderHub({
      onPlay,
      history: [live],
      favorites: [favorite],
      continueWatching: [
        { channel: movie, position: 600, duration: 1200, updatedAt: 1 },
        { channel: channel('m2', 'Sem capa'), position: 60, duration: 3600, updatedAt: 0 },
      ],
    })
    expect(screen.getByRole('heading', { name: 'Continue de onde parou' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Continuar Filme de 10:00' }))
    expect(onPlay).toHaveBeenCalledWith(movie)
    expect(screen.getByText('10:00 de 20:00')).toBeInTheDocument()
    expect(screen.getByText('Assistido recentemente')).toBeInTheDocument()
    expect(screen.getByText('Meus favoritos')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /assistir canal favorito/i })).toBeInTheDocument()
  })

  it('atalhos e plataformas navegam dentro do Hub ou abrem fora', () => {
    const navigate = vi.fn()
    const onSearch = vi.fn()
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    renderHub({ backendReady: false, backendState: null, onNavigate: navigate, onSearch })
    expect(screen.getByText(/Backend iniciando/)).toBeInTheDocument()
    expect(screen.getByText(/PWA preparando/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /ao vivo/i }))
    fireEvent.click(screen.getByRole('button', { name: /cinema/i }))
    fireEvent.click(screen.getByRole('button', { name: /buscar/i }))
    fireEvent.click(screen.getByRole('button', { name: /TV & Desktop/ }))
    fireEvent.click(screen.getByRole('button', { name: /Web & iOS/ }))
    fireEvent.click(screen.getByRole('button', { name: /Operações & CLI/ }))
    fireEvent.click(screen.getByRole('button', { name: /Android & TV/ }))

    expect(navigate.mock.calls.map(call => call[0])).toEqual(['destaque', '__cinema__', 'destaque', 'destaque', '__operations__'])
    expect(onSearch).toHaveBeenCalled()
    expect(open).toHaveBeenCalledWith(expect.stringContaining('android.md'), '_blank', 'noopener,noreferrer')
    open.mockRestore()
  })

  it('no Electron mostra o ambiente nativo e abre a PWA no navegador', () => {
    const shellOpen = vi.fn().mockResolvedValue(undefined)
    window.electron = { platform: 'linux', shellOpen } as unknown as Window['electron']
    renderHub()
    expect(screen.getByText('Linux · Wayland/X11')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Web & iOS/ }))
    expect(shellOpen).toHaveBeenCalledWith('http://127.0.0.1:8472/app/')
    window.electron = { platform: 'haiku', shellOpen } as unknown as Window['electron']
    renderHub()
    expect(screen.getByText('Desktop nativo')).toBeInTheDocument()
  })
})
