import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AppContext } from '@/context/AppContext'
import { makeAppContext } from '../../test/appContext'
import { defaults, destinations, identity, workspace, type Saved } from '@/lib/workspace'
import { parseRoute, routeHash } from '@/lib/routes'
import { EMPTY_LIBRARY, fromDocument, toDocument } from '@/lib/library'
import NavigationEditor from './NavigationEditor'
import { Administration, SaveButton, SavedPage } from './LibraryPages'

describe('Navegação pessoal', () => {
  it('abre links diretos e recupera configurações válidas do servidor', () => {
    for (const slug of ['__guide__','__resume__','__list__','__addons__','__admin__']) {
      expect(parseRoute(routeHash(slug)).slug).toBe(slug)
    }
    const prefs = workspace({order:['radio','radio'], tabs:['radio'], pins:['__hub__','todos'], home:'__search__'})
    expect(prefs).toMatchObject({tabs:defaults, home:'__hub__', pins:['todos']})
    expect(prefs.order).toHaveLength(destinations.length)
    expect(prefs.order?.[0]).toBe('radio')
    expect(fromDocument(toDocument({...EMPTY_LIBRARY, workspace:prefs})).workspace).toEqual(prefs)
  })

  it('move dentro do grupo, troca atalhos sem repetir, oculta, fixa e restaura', () => {
    const customize = vi.fn()
    render(<AppContext.Provider value={makeAppContext({customize})}>
      <NavigationEditor categories={[{slug:'noticias',title:'Notícias', count:12}]} />
    </AppContext.Provider>)
    fireEvent.click(screen.getByText('Personalizar navegação'))
    expect(screen.getByLabelText('Subir aba TV ao vivo')).toBeDisabled()
    fireEvent.click(screen.getByLabelText('Subir aba Guia'))
    expect(customize.mock.calls[0][0].order.slice(2,4)).toEqual(['__guide__','__live__'])
    fireEvent.change(screen.getByLabelText('Atalho 1'),{target:{value:'__cinema__'}})
    expect(customize).toHaveBeenLastCalledWith({tabs:['__cinema__','__live__','__hub__','__search__']})
    fireEvent.click(screen.getByRole('checkbox',{name:'Rádio'}))
    expect(customize).toHaveBeenLastCalledWith({hidden:['radio']})
    fireEvent.click(screen.getByText('Notícias'))
    expect(customize).toHaveBeenLastCalledWith({pins:['noticias']})
    fireEvent.click(screen.getByText('Restaurar navegação padrão'))
    expect(customize).toHaveBeenLastCalledWith(expect.objectContaining({tabs:defaults,order:destinations,hidden:[],pins:[]}))
  })

  it('salva sem credenciais, compartilha a identidade IMDb e permite remover', () => {
    const customize = vi.fn()
    const entry = {kind:'movie',item:{id:'1',title:'Teste',url:'stream',headers:{token:'segredo'},meta:{imdb_id:'tt123'}}} as Saved
    const addon = {kind:'addon',item:{id:'tt123',type:'movie',name:'Teste'}} as Saved
    expect(identity(entry)).toBe(identity(addon))
    const view = render(<AppContext.Provider value={makeAppContext({customize})}><SaveButton entry={entry}/></AppContext.Provider>)
    fireEvent.click(screen.getByText('Minha lista'))
    const prefs = customize.mock.calls[0][0]
    expect(prefs.saved[0].item.url).toBe('')
    expect(JSON.stringify(prefs)).not.toContain('segredo')
    view.rerender(<AppContext.Provider value={makeAppContext({customize,workspace:prefs})}>
      <SavedPage navigate={vi.fn()} begin={vi.fn()}/><SaveButton entry={addon}/>
    </AppContext.Provider>)
    expect(screen.getByText('Na minha lista')).toHaveAttribute('aria-pressed','true')
    fireEvent.click(screen.getByLabelText('Remover Teste'))
    expect(customize).toHaveBeenLastCalledWith({saved:[]})
  })

  it('abre o diagnóstico pela administração', () => {
    const navigate = vi.fn()
    render(<Administration navigate={navigate}/>)
    fireEvent.click(screen.getByText('Diagnóstico'))
    expect(navigate).toHaveBeenCalledWith('__debug__')
  })
})

describe('Abrir um título salvo', () => {
  it('consulta a fonte atual e informa quando não há mais uma correspondência', async () => {
    const play = vi.fn()
    const api = await import('@/api/client')
    const entry = { kind:'movie' as const, item:{
      id:'m1', title:'A viagem', genre:'Drama', logo:'', source:'', language:'pt', country:'BR', url:'',
    }}
    const page = {ok:true, available:true, total:1, offset:0, limit:100}
    const movies = vi.spyOn(api,'fetchVodMovies')
      .mockResolvedValueOnce({...page,items:[]})
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce({...page,items:[{...entry.item,url:'https://example.invalid/video'}]})
    try {
      render(<AppContext.Provider value={makeAppContext({workspace:{saved:[entry]}})}>
        <SavedPage navigate={vi.fn()} begin={() => play}/>
      </AppContext.Provider>)
      fireEvent.click(screen.getByText('A viagem'))
      expect(await screen.findByRole('alert')).toHaveTextContent(/indisponível/)
      fireEvent.click(screen.getByText('A viagem'))
      expect(await screen.findByText(/Não foi possível consultar/)).toBeInTheDocument()
      expect(play).not.toHaveBeenCalled()
      fireEvent.click(screen.getByText('A viagem'))
      await waitFor(() => expect(play).toHaveBeenCalledWith(expect.objectContaining({url:'https://example.invalid/video'})))
    } finally {
      movies.mockRestore()
    }
  })

  it('salva o filme sem URLs e toca com todas as fontes atuais', async () => {
    const api = await import('@/api/client')
    const source = (id: string) => ({ id, title: 'A viagem', url: `https://${id}.example.test/v`, source: id, quality: '', language: 'pt' })
    const item = {
      id: 'm1', title: 'A viagem', genre: 'Drama', logo: '', source: 'm1', language: 'pt', country: 'BR',
      url: 'https://m1.example.test/v', sources: [source('m1'), source('m2')],
    }
    const customize = vi.fn()
    render(<AppContext.Provider value={makeAppContext({ workspace: {}, customize })}><SaveButton entry={{ kind: 'movie', item }} /></AppContext.Provider>)
    fireEvent.click(screen.getByRole('button'))
    expect(JSON.stringify(customize.mock.lastCall?.[0])).not.toContain('example.test')

    // Salvo pela segunda cópia: o título de hoje a contém, então ele abre.
    const play = vi.fn()
    const movies = vi.spyOn(api, 'fetchVodMovies').mockResolvedValue({
      ok: true, available: true, total: 1, offset: 0, limit: 100, items: [{ ...item, title: 'A Viagem (2020)' }],
    })
    try {
      const saved = [{ kind: 'movie', item: { ...item, id: 'm2', url: '', source: '', sources: undefined } }] as Saved[]
      render(<AppContext.Provider value={makeAppContext({ workspace: { saved } })}><SavedPage navigate={vi.fn()} begin={() => play} /></AppContext.Provider>)
      fireEvent.click(screen.getByText('A viagem'))
      await waitFor(() => expect(play).toHaveBeenCalled())
      expect(play.mock.lastCall?.[1].map((v: { id: string }) => v.id)).toEqual(['m1', 'm2'])
    } finally {
      movies.mockRestore()
    }
  })

  it('abre as fichas de séries e addons no Cinema', async () => {
    const navigate = vi.fn()
    const { takeSeries, takeAddonTitle } = await import('@/lib/cinemaIntent')
    const saved = [
      {kind:'addon',item:{id:'tt123', type:'movie', name:'Filme salvo'}},
      {kind:'series',item:{id:'s9',title:'Série salva'}},
    ] as Saved[]
    render(<AppContext.Provider value={makeAppContext({workspace:{saved}})}>
      <SavedPage navigate={navigate} begin={vi.fn()}/>
    </AppContext.Provider>)
    fireEvent.click(screen.getByText('Filme salvo'))
    expect(takeAddonTitle()?.id).toBe('tt123')
    fireEvent.click(screen.getByText('Série salva'))
    expect(takeSeries()?.id).toBe('s9')
    expect(navigate).toHaveBeenCalledTimes(2)
    expect(navigate).toHaveBeenCalledWith('__cinema__')
  })
})
