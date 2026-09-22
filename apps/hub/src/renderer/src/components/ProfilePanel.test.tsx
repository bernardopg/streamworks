import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppContext } from '@/context/AppContext'
import type { Category, Channel } from '@/types'
import ProfilePanel from './ProfilePanel'

const channel = (id: string, group = 'Esportes'): Channel => ({
  id, title: `Canal ${id}`, url: `http://x/${id}.m3u8`, logo: '',
  group, source: 'br-test', quality: 'HD', tvg_id: id,
})

const category = (slug: string, title: string): Category =>
  ({ slug, title, count: 1 }) as unknown as Category

function renderPanel(props: Partial<React.ComponentProps<typeof ProfilePanel>> = {}, overrides = {}) {
  const context = {
    favorites: [channel('f1')],
    isFavorite: () => true,
    toggleFavorite: vi.fn(),
    history: [channel('h1'), channel('h2', 'Filmes'), channel('h3', '')],
    pushHistory: vi.fn(),
    removeHistory: vi.fn(),
    clearHistory: vi.fn(),
    nowPlaying: null,
    mpvAvailable: false,
    ...overrides,
  }
  render(
    <AppContext.Provider value={context as never}>
      <ProfilePanel {...props} />
    </AppContext.Provider>,
  )
  return context
}

function importFile(content: string) {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement
  fireEvent.change(input, { target: { files: [new File([content], 'favs.json')] } })
}

beforeEach(() => localStorage.clear())

describe('ProfilePanel', () => {
  it('edita e persiste o nome de exibição', async () => {
    const user = userEvent.setup()
    renderPanel()
    expect(screen.getByText(/mpv ausente/)).toBeInTheDocument()
    expect(screen.getByText('Sem grupo')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Você/ }))
    await user.type(screen.getByPlaceholderText('Seu nome'), 'ana{Enter}')
    expect(localStorage.getItem('iptv_display_name')).toBe('ana')
    expect(screen.getByRole('heading', { name: 'ana' })).toBeInTheDocument()
    expect(screen.getByText('A')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^ana/ }))
    await user.clear(screen.getByPlaceholderText('Seu nome'))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(localStorage.getItem('iptv_display_name')).toBe('')
  })

  it('limpa e remove itens do histórico', async () => {
    const user = userEvent.setup()
    const context = renderPanel()
    await user.click(screen.getByRole('button', { name: 'Remover Canal h1 do histórico' }))
    expect(context.removeHistory).toHaveBeenCalledWith('h1')
    await user.click(screen.getByRole('button', { name: 'Limpar histórico' }))
    expect(context.clearHistory).toHaveBeenCalled()
  })

  it('omite gosto e histórico sem reproduções', () => {
    renderPanel({}, { history: [], favorites: [] })
    expect(screen.queryByText(/Seu gosto/)).not.toBeInTheDocument()
    expect(screen.queryByText('Assistidos recentemente')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Exportar JSON' })).toBeDisabled()
  })

  it('exporta os favoritos como arquivo JSON', async () => {
    const user = userEvent.setup()
    const createObjectURL = vi.fn(() => 'blob:favs')
    const revokeObjectURL = vi.fn()
    Object.assign(URL, { createObjectURL, revokeObjectURL })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    renderPanel()

    await user.click(screen.getByRole('button', { name: 'Exportar JSON' }))

    expect(createObjectURL).toHaveBeenCalledWith(expect.any(Blob))
    expect(click).toHaveBeenCalled()
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:favs')
    click.mockRestore()
  })

  it('importa favoritos mesclando por id e reporta falhas', async () => {
    localStorage.setItem('iptv_favorites_v1', JSON.stringify([channel('a'), channel('b')]))
    const user = userEvent.setup()
    renderPanel()
    const picker = vi.spyOn(HTMLInputElement.prototype, 'click')
    await user.click(screen.getByRole('button', { name: 'Importar JSON' }))
    expect(picker).toHaveBeenCalled()
    picker.mockRestore()

    importFile(JSON.stringify([{ ...channel('b'), title: 'Novo B' }, channel('c'), { id: '' }]))
    await screen.findByText('3 favoritos importados. Recarregue para aplicar.')
    const saved = JSON.parse(localStorage.getItem('iptv_favorites_v1') ?? '[]') as Channel[]
    expect(saved.map(c => c.id)).toEqual(['a', 'b', 'c'])
    expect(saved[1].title).toBe('Novo B')

    importFile('{"id":1}')
    await screen.findByText('Falha ao importar: formato inválido')
    importFile('não é json')
    await screen.findByText(/^Falha ao importar: /)

    const input = document.querySelector('input[type="file"]') as HTMLInputElement
    fireEvent.change(input, { target: { files: [] } })
  })

  it('organiza, renomeia e remove categorias do menu lateral', async () => {
    const user = userEvent.setup()
    const onVisibility = vi.fn()
    const onMove = vi.fn()
    const onRemove = vi.fn()
    const onRename = vi.fn().mockReturnValueOnce(false).mockReturnValue(true)
    renderPanel({
      sidebarCategories: [category('esportes', 'Esportes'), category('custom-x1', 'Minha')],
      hiddenSidebarCategories: ['custom-x1'],
      customSidebarCategories: [{ id: 'x1', title: 'Minha', sourceSlugs: ['esportes'] }] as never,
      onSidebarVisibilityChange: onVisibility,
      onMoveSidebarCategory: onMove,
      onRemoveSidebarCategory: onRemove,
      onRenameSidebarCategory: onRename,
    })

    expect(screen.getByRole('button', { name: 'Mover Esportes para cima' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Mover Minha para baixo' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Mover Esportes para baixo' }))
    await user.click(screen.getByRole('button', { name: 'Mover Minha para cima' }))
    expect(onMove.mock.calls).toEqual([['esportes', 1], ['custom-x1', -1]])

    await user.click(screen.getByRole('button', { name: 'Ocultar Esportes' }))
    await user.click(screen.getByRole('button', { name: 'Mostrar Minha' }))
    expect(onVisibility.mock.calls).toEqual([['esportes', false], ['custom-x1', true]])

    await user.click(screen.getByRole('button', { name: 'Excluir categoria Minha' }))
    expect(onRemove).toHaveBeenCalledWith('x1')
    expect(screen.queryByRole('button', { name: 'Excluir categoria Esportes' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Renomear Esportes' }))
    const field = screen.getByRole('textbox', { name: 'Novo nome de Esportes' })
    await user.clear(field)
    expect(screen.getByRole('button', { name: 'Salvar nome de Esportes' })).toBeDisabled()
    await user.type(field, 'Futebol{Enter}')
    // O primeiro save é recusado pelo pai: a edição continua aberta.
    expect(onRename).toHaveBeenLastCalledWith('esportes', 'Futebol')
    await user.click(screen.getByRole('button', { name: 'Salvar nome de Esportes' }))
    expect(screen.queryByRole('textbox', { name: 'Novo nome de Esportes' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Renomear Esportes' }))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('textbox', { name: 'Novo nome de Esportes' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Renomear Esportes' }))
    await user.click(screen.getByRole('button', { name: 'Cancelar renomeação' }))
    expect(screen.queryByRole('textbox', { name: 'Novo nome de Esportes' })).not.toBeInTheDocument()
  })

  it('cria categoria personalizada combinando seções', async () => {
    const user = userEvent.setup()
    const onAdd = vi.fn().mockReturnValueOnce(false).mockReturnValue(true)
    renderPanel({
      sidebarCategories: [category('esportes', 'Esportes')],
      sourceCategories: [category('todos', 'Todos'), category('esportes', 'Esportes'), category('filmes', 'Filmes')],
      onAddSidebarCategory: onAdd,
    })
    const create = screen.getByRole('button', { name: 'Criar' })
    const name = screen.getByRole('textbox', { name: 'Nome da categoria personalizada' })
    expect(screen.queryByRole('button', { name: 'Todos' })).not.toBeInTheDocument()

    await user.type(name, 'Mix')
    expect(create).toBeDisabled()
    const filmes = screen.getByRole('button', { name: 'Filmes' })
    await user.click(filmes)
    await user.click(screen.getByRole('button', { name: 'Esportes', pressed: false }))
    await user.click(filmes)
    expect(filmes).toHaveAttribute('aria-pressed', 'false')
    await user.click(filmes)

    await user.click(create)
    expect(onAdd).toHaveBeenLastCalledWith('Mix', ['esportes', 'filmes'])
    expect(name).toHaveValue('Mix')
    await user.type(name, '{Enter}')
    await waitFor(() => expect(name).toHaveValue(''))
    expect(create).toBeDisabled()
  })
})
