import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { makeAppContext } from '../../test/appContext'
import { channelToGroup } from '@/lib/groups'
import type { Channel } from '@/types'
import CategoryGrid from './CategoryGrid'
import { fetchCategoryBrands, fetchChannelGroups } from '@/api/client'

vi.mock('@/api/client', () => ({
  apiProbe: vi.fn().mockResolvedValue({ ok: true }),
  fetchChannelGroups: vi.fn(),
  fetchCategoryBrands: vi.fn().mockResolvedValue({ ok: true, category: '', brands: [] }),
}))

const sportv: Channel = {
  id: 'sportv',
  title: 'SporTV',
  url: 'http://stream.test/sportv.m3u8',
  logo: '',
  group: 'Esportes',
  source: 'test',
  quality: 'HD',
  tvg_id: 'sportv',
}

describe('CategoryGrid', () => {
  it('remove grupos repetidos antes de renderizar os cards', () => {
    const group = channelToGroup(sportv)
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})

    render(
      <AppContext.Provider value={makeAppContext()}>
        <CategoryGrid
          category={{ slug: 'esportes', title: 'Esportes', count: 1 }}
          groups={[group, group]}
          brandFilter={null}
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
        />
      </AppContext.Provider>,
    )

    expect(screen.getAllByRole('button', { name: /assistir sportv/i })).toHaveLength(1)
    expect(consoleError).not.toHaveBeenCalled()
  })

  it('mostra favoritos primeiro e países em ordem alfabética', async () => {
    const argentina = {
      ...channelToGroup({ ...sportv, id: 'zeta', title: 'Zeta Sports', categories: ['esportes'] }),
      country: 'AR',
    }
    const brasil = {
      ...channelToGroup({ ...sportv, id: 'alpha', title: 'Alpha Sports', categories: ['esportes'] }),
      country: 'BR',
    }
    vi.mocked(fetchChannelGroups).mockResolvedValue({
      ok: true,
      total: 1,
      offset: 0,
      limit: 60,
      countries: [{ country: 'AR', count: 1 }, { country: 'BR', count: 1 }],
      groups: [argentina],
    })

    render(
      <AppContext.Provider value={makeAppContext({
        favorites: [brasil.primary],
        favoriteEntries: [{ key: brasil.key, channel: brasil.primary, addedAt: 1 }],
        isFavorite: group => group.key === brasil.key,
      })}>
        <CategoryGrid
          category={{ slug: 'esportes', title: 'Esportes', count: 2 }}
          groups={[brasil, argentina]}
          countries={[{ country: 'BR', count: 1 }, { country: 'AR', count: 1 }]}
          brandFilter={null}
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
        />
      </AppContext.Provider>,
    )

    expect(screen.getAllByRole('heading', { level: 3 }).map(heading => heading.textContent)).toEqual([
      'Favoritos',
      'Argentina',
    ])
    expect(screen.getAllByRole('button', { name: /assistir alpha sports/i })).toHaveLength(1)

    // País agora é um dropdown: abre a lista e escolhe a opção.
    fireEvent.click(screen.getByRole('button', { name: /^país/i }))
    fireEvent.click(screen.getByRole('option', { name: /argentina/i }).querySelector('button')!)
    await waitFor(() => expect(fetchChannelGroups).toHaveBeenCalledWith(
      expect.objectContaining({ category: 'esportes', country: 'AR', sort: 'country' }),
    ))
  })

  it('pede o recorte da marca ao servidor em vez de filtrar a página carregada', async () => {
    // A prateleira carregada só tem um SporTV; os outros estão em páginas que o
    // usuário nunca alcançaria com o filtro aplicado no cliente.
    // jsdom não traz IntersectionObserver; o scroll infinito só precisa existir.
    vi.stubGlobal('IntersectionObserver', class {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
      takeRecords(): [] { return [] }
      root = null
      rootMargin = ''
      thresholds = []
    })
    const sportv2 = { ...sportv, id: 'sportv2', title: 'SporTV 2' }
    const sportv3 = { ...sportv, id: 'sportv3', title: 'SporTV 3' }
    vi.mocked(fetchChannelGroups).mockResolvedValue({
      ok: true,
      total: 3,
      offset: 0,
      limit: 60,
      groups: [sportv, sportv2, sportv3].map(channelToGroup),
    })

    render(
      <AppContext.Provider value={makeAppContext()}>
        <CategoryGrid
          category={{ slug: 'esportes', title: 'Esportes', count: 548 }}
          groups={[channelToGroup(sportv)]}
          brandFilter="SPORTV"
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
        />
      </AppContext.Provider>,
    )

    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /assistir sportv/i })).toHaveLength(3)
    })
    expect(fetchChannelGroups).toHaveBeenCalledWith(
      expect.objectContaining({ category: 'esportes', brand: 'SPORTV' }),
    )
  })

  it('filtra pelo índice único: saúde, qualidade e classificação', async () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({
      ok: true,
      category: 'todos',
      brands: [],
      facets: {
        genre: [{ value: 'esportes', label: 'Esportes', count: 4 }],
        quality: [{ value: 'FHD', label: 'FHD', count: 2 }],
        format: [{ value: 'HLS', label: 'HLS', count: 3 }],
        health: [
          { value: 'ok', label: 'Funcionando', count: 3 },
          { value: 'falhou', label: 'Falhou', count: 1 },
        ],
      },
    })
    vi.mocked(fetchChannelGroups).mockResolvedValue({
      ok: true, total: 1, offset: 0, limit: 60, groups: [channelToGroup(sportv)],
      facets: { health: [{ value: 'ok', label: 'Funcionando', count: 3 }] },
    })

    render(
      <AppContext.Provider value={makeAppContext()}>
        <CategoryGrid
          category={{ slug: 'todos', title: 'Todos os Canais', count: 1 }}
          groups={[channelToGroup(sportv)]}
          brandFilter={null}
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
        />
      </AppContext.Provider>,
    )

    // Saúde abre em "Funcionando"; "Todas" pede health=all ao servidor.
    fireEvent.click(await screen.findByRole('button', { name: /^saúde/i }))
    fireEvent.click(screen.getByRole('option', { name: /todas/i }).querySelector('button')!)
    await waitFor(() => expect(fetchChannelGroups).toHaveBeenCalledWith(
      expect.objectContaining({ category: 'todos', health: 'all' }),
    ))

    fireEvent.click(screen.getByRole('button', { name: /^qualidade/i }))
    fireEvent.click(screen.getByRole('option', { name: /fhd/i }).querySelector('button')!)
    await waitFor(() => expect(fetchChannelGroups).toHaveBeenCalledWith(
      expect.objectContaining({ quality: 'FHD', health: 'all' }),
    ))

    fireEvent.click(screen.getByRole('button', { name: /^categoria/i }))
    fireEvent.click(screen.getByRole('option', { name: /esportes/i }).querySelector('button')!)
    fireEvent.click(screen.getByRole('button', { name: /^formato/i }))
    fireEvent.click(screen.getByRole('option', { name: /hls/i }).querySelector('button')!)
    fireEvent.click(screen.getByRole('button', { name: /^classificação/i }))
    fireEvent.click(screen.getByRole('option', { name: /\+18/i }).querySelector('button')!)
    await waitFor(() => expect(fetchChannelGroups).toHaveBeenCalledWith(
      expect.objectContaining({ genre: 'esportes', format: 'HLS', adult: '1' }),
    ))
  })

  it('mostra o total do servidor, não só a página carregada', async () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({
      ok: true, category: 'todos', brands: [],
      facets: { health: [{ value: 'ok', label: 'Funcionando', count: 3 }] },
    })
    const group = { ...channelToGroup(sportv), country: '' }
    vi.mocked(fetchChannelGroups).mockResolvedValue({
      ok: true, total: 67, offset: 0, limit: 60, groups: [group],
      countries: [{ country: '', count: 9 }],
      facets: { health: [{ value: 'ok', label: 'Funcionando', count: 3 }] },
    })

    render(
      <AppContext.Provider value={makeAppContext()}>
        <CategoryGrid
          category={{ slug: 'todos', title: 'Todos os Canais', count: 1 }}
          groups={[group]}
          brandFilter={null}
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
        />
      </AppContext.Provider>,
    )

    fireEvent.click(await screen.findByRole('button', { name: /^saúde/i }))
    fireEvent.click(screen.getByRole('option', { name: /todas/i }).querySelector('button')!)
    // Cabeçalho com o total da consulta; seção com a contagem da faceta.
    expect(await screen.findByText('67')).toBeInTheDocument()
    const section = screen.getByRole('region', { name: /sem país/i })
    expect(section).toHaveTextContent('9')
  })

  it('filtra por modalidade e emissora pelos dropdowns', async () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({
      ok: true,
      category: 'esportes',
      brands: [
        { brand: 'NBA', count: 3, kind: 'sport' },
        { brand: 'Lutas', count: 2, kind: 'sport' },
        { brand: 'ESPN', count: 6, kind: 'brand' },
      ],
    })
    vi.mocked(fetchChannelGroups).mockResolvedValue({
      ok: true, total: 1, offset: 0, limit: 60, groups: [channelToGroup(sportv)],
    })
    const onSelectBrand = vi.fn()

    render(
      <AppContext.Provider value={makeAppContext()}>
        <CategoryGrid
          category={{ slug: 'esportes', title: 'Esportes', count: 1 }}
          groups={[channelToGroup(sportv)]}
          brandFilter={null}
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
          onSelectBrand={onSelectBrand}
        />
      </AppContext.Provider>,
    )

    fireEvent.click(await screen.findByRole('button', { name: /^modalidade/i }))
    fireEvent.click(screen.getByRole('option', { name: /lutas/i }).querySelector('button')!)
    await waitFor(() => expect(fetchChannelGroups).toHaveBeenCalledWith(
      expect.objectContaining({ category: 'esportes', sport: 'Lutas' }),
    ))

    fireEvent.click(screen.getByRole('button', { name: /^emissora/i }))
    fireEvent.click(screen.getByRole('option', { name: /espn/i }).querySelector('button')!)
    expect(onSelectBrand).toHaveBeenCalledWith('ESPN')
  })

  it('abre pelo país do sistema, mostra o total da categoria e informa a ordem ao zapping', () => {
    const languages = vi.spyOn(navigator, 'languages', 'get').mockReturnValue(['pt-BR'])
    const make = (id: string, title: string, country: string) => ({ ...channelToGroup({ ...sportv, id, title }), country })
    const groups = [make('ar', 'Zeta AR', 'AR'), make('br', 'Alpha BR', 'BR'), make('cl', 'Beta CL', 'CL')]
    const onGroupsChange = vi.fn()
    render(
      <AppContext.Provider value={makeAppContext()}>
        <CategoryGrid
          category={{ slug: 'esportes', title: 'Esportes', count: 703 }}
          groups={groups}
          brandFilter={null}
          onPlay={vi.fn()}
          onClearBrand={vi.fn()}
          onGroupsChange={onGroupsChange}
        />
      </AppContext.Provider>,
    )
    expect(screen.getAllByRole('heading', { level: 3 }).map(heading => heading.textContent)).toEqual([
      'Brasil',
      'Argentina',
      'Chile',
    ])
    expect(screen.getByText('703')).toBeInTheDocument()
    expect(onGroupsChange).toHaveBeenLastCalledWith([groups[1], groups[0], groups[2]])
    languages.mockRestore()
  })
})


describe('CategoryGrid - COV-07: bordas', () => {
  const make = (id: string, title: string, country: string) => ({
    ...channelToGroup({ ...sportv, id, title, categories: ['esportes'] }),
    country,
  })

  function renderGrid(props: Partial<React.ComponentProps<typeof CategoryGrid>> = {}, context = {}) {
    const onClearBrand = vi.fn()
    const utils = render(
      <AppContext.Provider value={makeAppContext(context)}>
        <CategoryGrid
          category={{ slug: 'esportes', title: 'Esportes', count: 3 }}
          groups={[]}
          brandFilter={null}
          onPlay={vi.fn()}
          onClearBrand={onClearBrand}
          {...props}
        />
      </AppContext.Provider>,
    )
    return { ...utils, onClearBrand }
  }

  it('rotula país vazio, América Latina e código sem nome conhecido', () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({ ok: true, category: '', brands: [] })
    renderGrid({
      groups: [make('a', 'Canal A', ''), make('b', 'Canal B', 'LATAM'), make('c', 'Canal C', 'XYZ')],
      category: { slug: 'esportes', title: 'Esportes', count: 3 },
    })
    const headings = screen.getAllByRole('heading', { level: 3 }).map(heading => heading.textContent ?? '')
    expect(headings.some(text => text.includes('América Latina'))).toBe(true)
    expect(headings.some(text => text.includes('Sem país'))).toBe(true)
    expect(headings.some(text => text.includes('XYZ'))).toBe(true)
  })

  it('a faixa de filtros não usa máscara: ela recortava a folha de opções no celular', () => {
    renderGrid()
    const strip = screen.getByRole('group', { name: 'Filtros' })
    // `mask-image` num ancestral esconde o descendente `fixed` fora da caixa.
    for (let node: HTMLElement | null = strip; node; node = node.parentElement) {
      expect(node.className).not.toContain('mask-image')
    }
    expect(strip.parentElement?.querySelector('[data-filter-fade]')).toHaveClass('pointer-events-none', 'sm:hidden')
  })

  it('carregar mais anexa a página seguinte e some no fim ou no erro', async () => {
    vi.mocked(fetchCategoryBrands).mockRejectedValue(new Error('offline'))
    vi.mocked(fetchChannelGroups)
      .mockResolvedValueOnce({ ok: true, total: 3, offset: 1, limit: 60, countries: [{ country: 'BR', count: 3 }], groups: [make('b', 'Canal B', 'BR')] })
      .mockResolvedValueOnce({ ok: true, total: 3, offset: 2, limit: 60, groups: [] })
    renderGrid({ groups: [make('a', 'Canal A', 'BR')] })
    fireEvent.click(screen.getByRole('button', { name: 'Carregar mais canais de Esportes' }))
    expect(await screen.findByRole('button', { name: /assistir canal b/i })).toBeInTheDocument()
    expect(fetchChannelGroups).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 1, sort: 'country' }))
    fireEvent.click(screen.getByRole('button', { name: 'Carregar mais canais de Esportes' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: /carregar mais/i })).not.toBeInTheDocument())
  })

  it('ESPN e ESPN@US do servidor contam como dois canais, na tela e na paginação', async () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({ ok: true, category: '', brands: [] })
    vi.mocked(fetchChannelGroups).mockResolvedValueOnce({ ok: true, total: 3, offset: 2, limit: 60, groups: [make('c', 'Canal C', 'BR')] })
    const groups = [{ ...make('br', 'ESPN', 'BR'), key: 'ESPN' }, { ...make('us', 'ESPN', 'US'), key: 'ESPN@US' }]
    const { rerender } = renderGrid({ groups, category: { slug: 'esportes', title: 'Esportes', count: 2 } })
    expect(screen.getByRole('heading', { level: 2 }).nextElementSibling).toHaveTextContent(/^2$/)
    expect(screen.getByRole('button', { name: 'Assistir ESPN, Brasil' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Assistir ESPN, Estados Unidos' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /carregar mais/i })).not.toBeInTheDocument()
    rerender(<></>)
    renderGrid({ groups })
    fireEvent.click(screen.getByRole('button', { name: 'Carregar mais canais de Esportes' }))
    await screen.findByRole('button', { name: /assistir canal c/i })
    expect(fetchChannelGroups).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 2 }))
  })

  it('card misto separado aqui avança a paginação como um card do servidor', async () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({ ok: true, category: '', brands: [] })
    vi.mocked(fetchChannelGroups).mockResolvedValueOnce({ ok: true, total: 2, offset: 1, limit: 60, groups: [make('c', 'Canal C', 'BR')] })
    const groups = [
      { ...make('br', 'ESPN', 'BR'), key: 'ESPN', server_key: 'ESPN' },
      { ...make('us', 'ESPN', 'US'), key: 'ESPN@US', server_key: 'ESPN' },
    ]
    renderGrid({ groups, category: { slug: 'esportes', title: 'Esportes', count: 2 } })
    fireEvent.click(screen.getByRole('button', { name: 'Carregar mais canais de Esportes' }))
    await screen.findByRole('button', { name: /assistir canal c/i })
    expect(fetchChannelGroups).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 1 }))
    expect(screen.getByRole('heading', { level: 2 }).nextElementSibling).toHaveTextContent(/^3$/)
  })

  it('erro ao carregar mais esconde o botão sem perder o que já está na tela', async () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({ ok: false } as never)
    vi.mocked(fetchChannelGroups).mockRejectedValueOnce(new Error('502'))
    renderGrid({ groups: [make('a', 'Canal A', 'BR')] })
    fireEvent.click(screen.getByRole('button', { name: 'Carregar mais canais de Esportes' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: /carregar mais/i })).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: /assistir canal a/i })).toBeInTheDocument()
  })

  it('busca sem resultado oferece limpar filtros; favorito fora da busca some', async () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({ ok: true, category: '', brands: [] })
    vi.mocked(fetchChannelGroups).mockResolvedValue({ ok: true, total: 0, offset: 0, limit: 60, groups: [], countries: [] })
    const favorite = make('fav', 'Favorito Esporte', 'BR')
    const { onClearBrand } = renderGrid(
      { groups: [make('a', 'Canal A', 'BR')] },
      {
        favorites: [favorite.primary],
        favoriteEntries: [{ key: favorite.key, channel: favorite.primary, addedAt: 1 }],
        isFavorite: () => false,
      },
    )
    expect(screen.getByRole('heading', { name: 'Favoritos' })).toBeInTheDocument()
    fireEvent.change(screen.getByPlaceholderText('Buscar em Esportes'), { target: { value: 'nada disso' } })
    expect(await screen.findByText('Nenhum canal encontrado')).toBeInTheDocument()
    expect(fetchChannelGroups).toHaveBeenCalledWith(expect.objectContaining({ q: 'nada disso' }))
    expect(screen.queryByRole('heading', { name: 'Favoritos' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Limpar filtros' }))
    expect(onClearBrand).toHaveBeenCalled()
    expect(screen.getByPlaceholderText('Buscar em Esportes')).toHaveValue('')
  })

  it('o X da busca limpa o campo', () => {
    vi.mocked(fetchCategoryBrands).mockResolvedValue({ ok: true, category: '', brands: [] })
    renderGrid({ groups: [make('a', 'Canal A', 'BR')] })
    fireEvent.change(screen.getByPlaceholderText('Buscar em Esportes'), { target: { value: 'abc' } })
    fireEvent.click(screen.getByRole('button', { name: 'Limpar busca' }))
    expect(screen.getByPlaceholderText('Buscar em Esportes')).toHaveValue('')
  })
})
