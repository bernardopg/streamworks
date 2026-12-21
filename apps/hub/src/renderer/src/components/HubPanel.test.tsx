import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { channelToGroup } from '@/lib/groups'
import type { Channel } from '@/types'
import { makeAppContext } from '../../test/appContext'
import HubPanel, { HOME_FAVORITES_PREVIEW, VERSION } from './HubPanel'

vi.mock('@/api/client', () => ({
  apiProbe: vi.fn().mockResolvedValue({ ok: true }),
  fetchChannelGroups: vi.fn(),
  fetchGuide: vi.fn().mockResolvedValue({ ok: true, ready: true, guide: {} }),
  apiBase: () => '',
}))

function channel(id: string, title: string, extra: Partial<Channel> = {}): Channel {
  return { id, title, url: `http://x/${id}`, logo: '', group: 'Geral', source: 's', quality: 'HD', tvg_id: id, ...extra }
}

function renderHub(props: Partial<React.ComponentProps<typeof HubPanel>> = {}, context = makeAppContext()) {
  render(
    <AppContext.Provider value={context}>
      <HubPanel onNavigate={() => {}} {...props} />
    </AppContext.Provider>,
  )
  return context
}

describe('HubPanel', () => {
  it('recomenda a categoria pelo histórico mesmo depois de renomeada', () => {
    const onNavigate = vi.fn()
    renderHub({ onNavigate, categories: [{ slug:'esportes', title:'Jogos', count:8 }],
      history:[channel('um','Canal Um',{categories:['todos','esportes']})] })
    fireEvent.click(screen.getByText('Mais de Jogos'))
    expect(onNavigate).toHaveBeenCalledWith('esportes')
  })

  it('mantém a versão no formato que a checagem de release lê', () => {
    expect(VERSION).toMatch(/^\d+\.\d+\.\d+$/)
  })

  it('vazio convida a favoritar e leva ao Ao vivo e ao Cinema', () => {
    const onNavigate = vi.fn()
    renderHub({ onNavigate })

    expect(screen.getByRole('heading', { name: 'Seus canais aparecem aqui' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /Favoritos/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /Assistidos recentemente/ })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ver canais ao vivo' }))
    fireEvent.click(screen.getByRole('button', { name: 'Abrir o Cinema' }))
    expect(onNavigate.mock.calls).toEqual([['destaque'], ['__cinema__']])
  })

  it('mostra só favoritos e assistidos recentemente', () => {
    const onPlay = vi.fn()
    renderHub({
      onPlay,
      favorites: [channelToGroup(channel('f1', 'Canal Favorito'))],
      history: [channel('c1', 'Canal Recente')],
    })

    const favorites = screen.getByRole('region', { name: /Favoritos/ })
    const history = screen.getByRole('region', { name: /Assistidos recentemente/ })
    expect(within(favorites).getByRole('button', { name: 'Assistir Canal Favorito' })).toBeInTheDocument()
    fireEvent.click(within(history).getByRole('button', { name: 'Assistir Canal Recente' }))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'c1' }), 'inline', undefined)

    // Nada de status do backend, plataformas, versão ou continuar assistindo.
    for (const gone of [/Backend/, /Plataformas/, /PWA/, /Continuar assistindo/, `v${VERSION}`]) {
      expect(screen.queryByText(gone)).not.toBeInTheDocument()
    }
    expect(screen.queryByRole('heading', { name: 'Seus canais aparecem aqui' })).not.toBeInTheDocument()
  })

  it('o coração de um canal recente chama o favorito do contexto', () => {
    const context = renderHub({ history: [channel('c1', 'Canal Recente')] })

    expect(screen.getByText(/Nenhum favorito ainda/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar favorito' }))
    expect(context.toggleFavorite).toHaveBeenCalledWith(expect.objectContaining({ key: 'c1' }))
  })

  it('limpa os recentes pelo botão da seção', () => {
    const onClearHistory = vi.fn()
    renderHub({ history: [channel('c1', 'Canal Recente')], onClearHistory })
    fireEvent.click(screen.getByRole('button', { name: 'Limpar' }))
    expect(onClearHistory).toHaveBeenCalledTimes(1)
  })

  it('sem ação de limpar, a seção de recentes não mostra o botão', () => {
    renderHub({ history: [channel('c1', 'Canal Recente')] })
    expect(screen.queryByRole('button', { name: 'Limpar' })).not.toBeInTheDocument()
  })

  it('favoritos além da prévia ficam atrás de "Mostrar todos"', () => {
    const many = Array.from({ length: HOME_FAVORITES_PREVIEW + 3 }, (_, index) =>
      channelToGroup(channel(`f${index}`, `Favorito ${index}`)))
    renderHub({ favorites: many })

    const cards = () => screen.getAllByRole('button', { name: /^Assistir Favorito \d+$/ })
    expect(cards()).toHaveLength(HOME_FAVORITES_PREVIEW)
    const toggle = screen.getByRole('button', { name: `Mostrar todos (${many.length})` })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(toggle)
    expect(cards()).toHaveLength(many.length)
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar menos' }))
    expect(cards()).toHaveLength(HOME_FAVORITES_PREVIEW)
  })

  it('até a prévia não oferece "Mostrar todos"', () => {
    renderHub({ favorites: [channelToGroup(channel('f1', 'Favorito'))] })
    expect(screen.queryByRole('button', { name: /Mostrar todos/ })).not.toBeInTheDocument()
  })
})
