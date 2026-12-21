import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Category, Channel } from '@/types'
import Sidebar from './Sidebar'
vi.mock('@/api/client', () => ({fetchAddons: async () => ({ addons: [] })}))

const categories: Category[] = [
  { slug: '__favorites__', title: 'Favoritos', count: 2 },
  { slug: '__history__', title: 'Recentes', count: 1 },
  { slug: 'todos', title: 'Todos', count: 12450 },
  { slug: 'esportes', title: 'Esportes', count: 120 },
]

const nowPlaying: Channel = {
  id: 'live',
  title: 'Canal ao vivo',
  url: 'http://example.test/live.m3u8',
  logo: '',
  group: 'Geral',
  source: 'test',
  quality: 'HD',
  tvg_id: 'live',
}

describe('Sidebar', () => {
  afterEach(() => {
    window.electron = undefined
  })

  it('fora do Electron reúne estatísticas na administração', async () => {
    const user = userEvent.setup()
    const onSelectCategory = vi.fn()
    render(
      <Sidebar categories={categories} activeCategory="__operations__" onSelectCategory={onSelectCategory} nowPlaying={null} />,
    )

    expect(screen.queryByRole('button', { name: /^operações$/i })).not.toBeInTheDocument()
    const stats = screen.getByRole('button', { name: /^administração$/i })
    expect(stats).toHaveAttribute('aria-current', 'page')
    await user.click(stats)
    expect(onSelectCategory).toHaveBeenCalledWith('__admin__')
  })

  it('renderiza grupos pessoais, categorias, sistema e dispara ações', async () => {
    window.electron = {} as Window['electron']
    const user = userEvent.setup()
    const onSelectCategory = vi.fn()
    const onClearHistory = vi.fn()

    render(
      <Sidebar
        categories={categories}
        activeCategory="esportes"
        onSelectCategory={onSelectCategory}
        onClearHistory={onClearHistory}
        nowPlaying={nowPlaying}
      />,
    )

    expect(screen.getByRole('navigation', { name: 'Biblioteca' })).toBeInTheDocument()
    const hubButton = screen.getByRole('button', { name: /^início$/i })
    const operationsButton = screen.getByRole('button', { name: /^administração$/i })
    expect(hubButton.compareDocumentPosition(operationsButton) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByText('Favoritos')).toBeInTheDocument()
    expect(screen.getByText('Histórico')).toBeInTheDocument()
    await user.click(screen.getByText('Categorias de TV'))
    expect(screen.getByText('12k')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /esportes/i })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByText('Canal ao vivo')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^administração$/i }))
    await user.click(screen.getByRole('button', { name: /todos/i }))
    await user.click(screen.getByRole('button', { name: /limpar histórico/i }))
    await user.click(screen.getByRole('button', { name: /configurações/i }))

    expect(onSelectCategory).toHaveBeenCalledWith('__admin__')
    expect(onSelectCategory).toHaveBeenCalledWith('todos')
    expect(onSelectCategory).toHaveBeenCalledWith('__settings__')
    expect(onClearHistory).toHaveBeenCalledTimes(1)
  })

  it('separa modalidades esportivas das emissoras e filtra pela modalidade', async () => {
    const user = userEvent.setup()
    const onSelectBrand = vi.fn()

    render(
      <Sidebar
        categories={[{ slug: 'esportes', title: 'Esportes', count: 44 }]}
        activeCategory="destaque"
        brandsByCategory={{
          esportes: [
            { brand: 'NBA', count: 3, kind: 'sport' },
            { brand: 'Lutas', count: 2, kind: 'sport' },
            { brand: 'ESPN', count: 6, kind: 'brand' },
          ],
        }}
        onSelectCategory={vi.fn()}
        onSelectBrand={onSelectBrand}
        nowPlaying={null}
      />,
    )

    await user.click(screen.getByRole('button', { name: /expandir esportes/i }))
    expect(await screen.findByText('Modalidades')).toBeInTheDocument()
    expect(screen.getByText('Emissoras')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Lutas/ }))
    expect(onSelectBrand).toHaveBeenCalledWith('esportes', 'Lutas')
  })

  it('expande marcas da categoria e dispara filtro por marca', async () => {
    const user = userEvent.setup()
    const onSelectBrand = vi.fn()
    const onExpandCategory = vi.fn()

    render(
      <Sidebar
        categories={[{ slug: 'esportes', title: 'Esportes', count: 44 }]}
        activeCategory="destaque"
        brandsByCategory={{ esportes: [{ brand: 'ESPN', count: 6 }, { brand: 'SPORTV', count: 2 }, { brand: 'RS SPORTS', count: 1 }] }}
        onSelectCategory={vi.fn()}
        onSelectBrand={onSelectBrand}
        onExpandCategory={onExpandCategory}
        nowPlaying={null}
      />,
    )

    // Dropdown fechado: marcas não visíveis.
    expect(screen.queryByRole('button', { name: /^ESPN/ })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /expandir esportes/i }))
    const espn = await screen.findByRole('button', { name: /^ESPN/ })
    expect(screen.getByRole('button', { name: /^RS SPORTS/ })).toBeInTheDocument()
    expect(onExpandCategory).toHaveBeenCalledWith('esportes')
    await user.click(espn)
    expect(onSelectBrand).toHaveBeenCalledWith('esportes', 'ESPN')
  })
})
