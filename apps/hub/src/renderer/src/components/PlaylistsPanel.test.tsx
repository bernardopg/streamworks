import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PlaylistsPanel from './PlaylistsPanel'
import { fetchPlaylists } from '@/api/client'
import type { PublishedPlaylist } from '@/api/client'

vi.mock('@/api/client', () => ({ fetchPlaylists: vi.fn() }))

const playlists: PublishedPlaylist[] = [
  { slug: 'functional', title: 'Tudo · Todos os canais validados', description: 'Completa.', section: 'Geral', entries: 33483, url: 'https://tv/p/t/playlists/functional.m3u' },
  { slug: 'brasil-esportes', title: 'Brasil · Esportes', description: 'Futebol e eventos.', section: 'Brasil', entries: 175, url: 'https://tv/p/t/playlists/profiles/brasil-esportes.m3u' },
  { slug: 'peru', title: 'Peru · Todos os canais', description: 'Canais peruanos.', section: 'Países', entries: 1, url: 'https://tv/p/t/playlists/profiles/peru.m3u' },
  { slug: 'novo', title: 'Sem seção', description: '', section: 'Outras', entries: null, url: null },
]

describe('PlaylistsPanel', () => {
  beforeEach(() => {
    vi.mocked(fetchPlaylists).mockResolvedValue({ ok: true, playlists, links: true })
  })

  it('agrupa por seção na ordem certa e mostra contexto, nome e canais', async () => {
    render(<PlaylistsPanel backendReady />)

    const headings = await screen.findAllByRole('heading', { level: 2 })
    expect(headings.map(h => h.textContent)).toEqual(['Geral', 'Brasil', 'Países', 'Outras'])
    const brasil = screen.getByRole('region', { name: 'Brasil' })
    expect(within(brasil).getByText('Esportes')).toBeInTheDocument()
    // A seção já diz "Brasil": o contexto repetido some.
    expect(within(within(brasil).getByRole('list')).queryByText('Brasil')).toBeNull()
    expect(screen.getByText('Peru')).toBeInTheDocument()
    expect(within(brasil).getByText('175 canais')).toBeInTheDocument()
    expect(screen.getByText('1 canal')).toBeInTheDocument()
    expect(screen.getByText('ainda não gerada')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Baixar Brasil · Esportes' })).toHaveAttribute(
      'href', 'https://tv/p/t/playlists/profiles/brasil-esportes.m3u',
    )
    // Sem link, sem botões.
    expect(screen.queryByRole('button', { name: /copiar link da playlist sem seção/i })).not.toBeInTheDocument()
  })

  it('filtra por seção e por busca sem acento', async () => {
    const user = userEvent.setup()
    render(<PlaylistsPanel backendReady />)
    await screen.findByText('Esportes')

    await user.click(screen.getByRole('tab', { name: 'Países' }))
    expect(screen.queryByText('Esportes')).not.toBeInTheDocument()
    expect(screen.getByText('Todos os canais')).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Todas' }))
    await user.type(screen.getByRole('searchbox', { name: 'Buscar playlist' }), 'peru')
    expect(screen.getAllByRole('listitem')).toHaveLength(1)

    await user.clear(screen.getByRole('searchbox', { name: 'Buscar playlist' }))
    await user.type(screen.getByRole('searchbox', { name: 'Buscar playlist' }), 'xyz')
    expect(screen.getByText('Nenhuma playlist encontrada.')).toBeInTheDocument()
  })

  it('copia o link quando disponível', async () => {
    const user = userEvent.setup()
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    render(<PlaylistsPanel backendReady />)

    await user.click(await screen.findByRole('button', { name: 'Copiar link da playlist Brasil · Esportes' }))
    expect(writeText).toHaveBeenCalledWith('https://tv/p/t/playlists/profiles/brasil-esportes.m3u')
    expect(await screen.findByText('Copiado')).toBeInTheDocument()
  })

  it('sem Clipboard API oferece o link para copiar à mão', async () => {
    const user = userEvent.setup()
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined })
    const prompt = vi.spyOn(window, 'prompt').mockReturnValue(null)
    render(<PlaylistsPanel backendReady />)

    await user.click(await screen.findByRole('button', { name: 'Copiar link da playlist Peru · Todos os canais' }))
    expect(prompt).toHaveBeenCalledWith('Copie o link da playlist:', 'https://tv/p/t/playlists/profiles/peru.m3u')
    prompt.mockRestore()
  })

  it('não busca antes do backend e mostra erro de rede', async () => {
    const { rerender } = render(<PlaylistsPanel backendReady={false} />)
    expect(fetchPlaylists).not.toHaveBeenCalled()

    vi.mocked(fetchPlaylists).mockRejectedValue(new Error('offline'))
    rerender(<PlaylistsPanel backendReady />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar')
    await waitFor(() => expect(fetchPlaylists).toHaveBeenCalledTimes(1))
  })
})

it('combina perfis neste navegador, restaura a seleção e permite desligar todos', async () => {
  localStorage.clear()
  const user = userEvent.setup()
  const onChange = vi.fn()
  vi.mocked(fetchPlaylists).mockResolvedValue({ ok: true, playlists, links: true })
  const view = render(<PlaylistsPanel backendReady onChange={onChange} />)
  const general = await screen.findByRole('switch', { name: /Tudo ·/ })
  expect(general).toBeChecked()
  await user.click(screen.getByRole('switch', { name: /Brasil ·/ }))
  expect(general).not.toBeChecked()
  await user.click(screen.getByRole('switch', { name: /Peru ·/ }))
  expect(onChange).toHaveBeenCalledTimes(2)
  view.unmount()
  render(<PlaylistsPanel backendReady />)
  const peru = await screen.findByRole('switch', { name: /Peru ·/ })
  const brasil = screen.getByRole('switch', { name: /Brasil ·/ })
  expect(peru).toBeChecked()
  expect(brasil).toBeChecked()
  await user.click(peru)
  await user.click(brasil)
  expect(screen.getByText('Nenhuma lista ativa')).toBeInTheDocument()
  expect(screen.getByRole('switch', { name: 'Sem seção' })).toBeDisabled()
  localStorage.clear()
})
