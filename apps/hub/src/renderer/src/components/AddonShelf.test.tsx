import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddonCatalog, fetchAddonCatalogs, fetchAddonMeta, searchAddons } from '@/api/client'
import type { AddonCatalogRow, AddonItem, AddonMiss } from '@/api/client'
import AddonShelf, { airedAt } from './AddonShelf'
import { openAddonTitle, peekAddonTitle } from '@/lib/cinemaIntent'

vi.mock('@/api/client', () => ({
  fetchAddonCatalogs: vi.fn(),
  fetchAddonCatalog: vi.fn(),
  fetchAddonMeta: vi.fn(),
  searchAddons: vi.fn(),
  // ADD-17: imagem `http` de lista sai pelo proxy do servidor.
  listImage: (url: string) => (url.startsWith('http://') ? `/api/logo-proxy?url=${encodeURIComponent(url)}` : url),
}))

// A lista de fontes tem teste próprio (AddonSources.test.tsx).
vi.mock('./AddonSources', () => ({
  default: (props: { type: string; id: string; title: { name: string; kind: string }; onPlay: (channel: unknown) => void }) => (
    <div data-testid="addon-sources" data-type={props.type} data-id={props.id} data-title={`${props.title.name}|${props.title.kind}`}>
      <button onClick={() => props.onPlay({ id: 'stub' })}>stub fonte</button>
    </div>
  ),
}))

const row: AddonCatalogRow = {
  addon: 'org.exemplo.um',
  addon_name: 'Addon Um',
  type: 'movie',
  id: 'destaques',
  name: 'Destaques',
  search: true,
  search_only: false,
  genres: [],
  paged: true,
}

const item: AddonItem = {
  id: 'sx:1',
  type: 'movie',
  name: 'Filme <i>Um</i>',
  poster: 'https://img.exemplo.invalid/um.jpg',
  poster_shape: 'poster',
  background: '',
  release_info: '2024',
  genres: ['Drama'],
  description: 'Sinopse\ncom duas linhas',
  imdb_rating: '7.5',
  runtime: '',
}

const slow: AddonMiss = {
  addon: 'org.exemplo.lento', addon_name: 'Addon Lento', status: 'timeout', reason: 'demorou a responder', pending: true,
  catalogs: [{ type: 'movie', id: 'filmes', name: 'Filmes', section: 'movie' }],
}
const paused: AddonMiss = { ...slow, status: 'circuit', reason: 'em pausa após falhas seguidas', pending: false }

function ready(...catalogs: AddonCatalogRow[]) {
  vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs })
  vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [item], has_more: false })
  vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: false, meta: null })
}

describe('AddonShelf', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('não aparece sem addons nem quando o servidor não conhece a rota', async () => {
    vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs: [] })
    const { container, unmount } = render(<AddonShelf onPlay={vi.fn()} />)
    await waitFor(() => expect(fetchAddonCatalogs).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
    unmount()

    vi.mocked(fetchAddonCatalogs).mockRejectedValue(new Error('HTTP 404'))
    const second = render(<AddonShelf onPlay={vi.fn()} />)
    await waitFor(() => expect(fetchAddonCatalogs).toHaveBeenCalledTimes(2))
    expect(second.container).toBeEmptyDOMElement()
  })

  it('diz no cartão o que o catálogo tem e o que não toca', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalog).mockResolvedValue({
      ok: true,
      has_more: false,
      items: [
        { ...item, name: 'Nosso', source: 'own' },
        { ...item, id: 'sx:2', name: 'Só ficha', source: 'none' },
        { ...item, id: 'sx:3', name: 'Talvez' },
      ],
    })
    render(<AddonShelf onPlay={vi.fn()} />)

    expect(await screen.findByRole('button', { name: 'Abrir Nosso, no catálogo' })).toHaveTextContent('No catálogo')
    expect(screen.getByRole('button', { name: 'Abrir Só ficha, sem fonte' })).toHaveTextContent('Sem fonte')
    // Quem depende de um addon de streams só se sabe abrindo a ficha.
    expect(screen.getByRole('button', { name: 'Abrir Talvez' })).not.toHaveTextContent(/fonte|catálogo/i)
  })

  it('mostra as fileiras, pagina e ignora catálogo só de busca', async () => {
    ready(row, { ...row, id: 'busca', name: 'Só busca', search_only: true })
    vi.mocked(fetchAddonCatalog)
      .mockResolvedValueOnce({ ok: true, items: [item], has_more: true, next_skip: 1 })
      .mockResolvedValueOnce({ ok: true, items: [item, { ...item, id: 'sx:2', name: 'Filme Dois', poster: '' }], has_more: false })
    render(<AddonShelf onPlay={vi.fn()} />)

    expect(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()
    expect(screen.getByText('Destaques')).toBeInTheDocument()
    expect(screen.getByText('Filmes · Addon Um')).toBeInTheDocument()
    expect(screen.queryByText('Só busca')).not.toBeInTheDocument()
    expect(fetchAddonCatalog).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Mais' }))
    expect(await screen.findByRole('button', { name: 'Abrir Filme Dois' })).toBeInTheDocument()
    expect(fetchAddonCatalog).toHaveBeenLastCalledWith(row, { skip: 1 })
    expect(screen.getAllByRole('button', { name: /^Abrir / })).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'Mais' })).not.toBeInTheDocument()
  })

  it('não repete o tipo quando a fileira já tem esse nome', async () => {
    ready({ ...row, id: 'filmes', name: 'Filmes', addon_name: 'Minha lista' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [item], has_more: false })
    render(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByText('Minha lista')).toBeInTheDocument()
    expect(screen.queryByText('Filmes · Minha lista')).not.toBeInTheDocument()
  })

  it('mostra a falha de uma fileira e tenta de novo', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalog)
      .mockResolvedValueOnce({ ok: false, items: [], error: 'o addon não respondeu a tempo' })
      .mockResolvedValueOnce({ ok: true, items: [item] })
    render(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByText('o addon não respondeu a tempo')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()
  })

  it('ADD-24: a fileira diz qual addon demorou e só ela é pedida de novo', async () => {
    const other = { ...row, addon: slow.addon, addon_name: slow.addon_name, id: 'filmes', name: 'Lentos' }
    ready(row, other)
    vi.mocked(fetchAddonCatalog).mockImplementation(async asked => asked.addon === slow.addon
      ? { ok: false, items: [], error: 'o addon não respondeu a tempo', unanswered: [slow] }
      : { ok: true, items: [item] })
    render(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByText('Addon Lento: demorou a responder')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()

    vi.mocked(fetchAddonCatalog).mockClear()
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [{ ...item, id: 'sx:9', name: 'Chegou' }] })
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByRole('button', { name: 'Abrir Chegou' })).toBeInTheDocument()
    expect(vi.mocked(fetchAddonCatalog).mock.calls).toEqual([[other, { skip: 0 }]])
    expect(screen.queryByText(/demorou a responder/)).not.toBeInTheDocument()
  })

  it('ADD-24: falha em "Mais" mantém os títulos e repete só a página que faltou', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalog)
      .mockResolvedValueOnce({ ok: true, items: [item], has_more: true, next_skip: 1 })
      .mockResolvedValueOnce({ ok: false, items: [], unanswered: [slow] })
      .mockResolvedValueOnce({ ok: true, items: [{ ...item, id: 'sx:2', name: 'Filme Dois' }], has_more: false })
    render(<AddonShelf onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Mais' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Tentar de novo' }))
    expect(screen.getByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Abrir Filme Dois' })).toBeInTheDocument()
    expect(vi.mocked(fetchAddonCatalog).mock.calls.map(call => call[1]?.skip)).toEqual([0, 1, 1])
    expect(screen.getByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()
  })

  it('ADD-24: addon em pausa é avisado, e as fileiras abertas não são refeitas quando ele volta', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs: [row], unanswered: [paused] })
    const { rerender } = render(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByText('Addon Lento: em pausa após falhas seguidas')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()
    rerender(<AddonShelf onPlay={vi.fn()} section="anime" />)
    expect(screen.queryByText(/em pausa/)).not.toBeInTheDocument()
    rerender(<AddonShelf onPlay={vi.fn()} section="movie" />)
    expect(screen.getByText(/em pausa/)).toBeInTheDocument()
    rerender(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' })).toBeInTheDocument()

    vi.mocked(fetchAddonCatalog).mockClear()
    const back = { ...row, addon: slow.addon, addon_name: slow.addon_name, id: 'filmes', name: 'Voltou' }
    vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs: [{ ...row }, back], unanswered: [] })
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByText('Voltou')).toBeInTheDocument()
    await waitFor(() => expect(vi.mocked(fetchAddonCatalog).mock.calls).toEqual([[back, { skip: 0 }]]))
    expect(screen.queryByText(/em pausa/)).not.toBeInTheDocument()
  })

  it('ADD-24: avisa mesmo quando todos os addons estão em pausa', async () => {
    vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs: [], unanswered: [paused] })
    render(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByRole('status')).toHaveTextContent('Addon Lento: em pausa após falhas seguidas')
  })

  it('ADD-24: a busca avisa quem faltou e a nova tentativa junta só o que falta', async () => {
    ready(row)
    const broken: AddonMiss = { ...slow, addon: 'org.exemplo.quebrado', addon_name: 'Quebrado', reason: 'respondeu com erro', pending: false,
      catalogs: [slow.catalogs[0], { ...slow.catalogs[0], id: 'outros' }] }
    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows: [{ ...row, items: [{ ...item, id: 'sx:9', name: 'Achado' }] }], unanswered: [slow, broken] })
    render(<AddonShelf onPlay={vi.fn()} />)
    fireEvent.change(await screen.findByLabelText('Buscar nos addons'), { target: { value: 'achado' } })
    expect(await screen.findByText('Addon Lento: demorou a responder · Quebrado: respondeu com erro')).toBeInTheDocument()

    vi.mocked(fetchAddonCatalog).mockReset()
    vi.mocked(fetchAddonCatalog).mockImplementation(async asked => {
      if (asked.addon === slow.addon) return { ok: true, items: [{ ...item, id: 'sx:10', name: 'Atrasado' }] }
      if (asked.id === 'outros') throw new Error('rede')
      return { ok: false, items: [] }
    })
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByRole('button', { name: 'Abrir Atrasado' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Abrir Achado' })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(/^Quebrado: respondeu com erro$/)
    expect(vi.mocked(fetchAddonCatalog).mock.calls.map(([asked, opts]) => [asked.addon, asked.id, opts])).toEqual([
      ['org.exemplo.lento', 'filmes', { search: 'achado' }],
      ['org.exemplo.quebrado', 'filmes', { search: 'achado' }],
      ['org.exemplo.quebrado', 'outros', { search: 'achado' }],
    ])
    expect(searchAddons).toHaveBeenCalledTimes(1)
  })

  it('ADD-24: a nova tentativa de uma busca antiga não mexe na busca atual', async () => {
    ready(row)
    vi.mocked(searchAddons).mockResolvedValueOnce({ ok: true, rows: [], unanswered: [slow] })
    render(<AddonShelf onPlay={vi.fn()} />)
    const input = await screen.findByLabelText('Buscar nos addons')
    fireEvent.change(input, { target: { value: 'antiga' } })
    const retry = await screen.findByRole('button', { name: 'Tentar de novo' })
    expect(screen.queryByText(/Nenhum addon encontrou/)).not.toBeInTheDocument()
    let answer!: (value: { ok: boolean; items: AddonItem[] }) => void
    vi.mocked(fetchAddonCatalog).mockReturnValue(new Promise(resolve => { answer = resolve }))
    fireEvent.click(retry)
    expect(await screen.findByRole('button', { name: 'Tentando…' })).toBeDisabled()
    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows: [{ ...row, items: [{ ...item, name: 'Nova' }] }] })
    fireEvent.change(input, { target: { value: 'nova' } })
    expect(await screen.findByRole('button', { name: 'Abrir Nova' })).toBeInTheDocument()
    await act(async () => answer({ ok: true, items: [{ ...item, name: 'Velha' }] }))
    expect(screen.queryByRole('button', { name: 'Abrir Velha' })).not.toBeInTheDocument()
  })

  it('some com a fileira vazia', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [] })
    render(<AddonShelf onPlay={vi.fn()} />)
    await waitFor(() => expect(fetchAddonCatalog).toHaveBeenCalled())
    await waitFor(() => expect(screen.queryByText('Destaques')).not.toBeInTheDocument())
  })

  it('busca nos addons e volta às fileiras ao limpar', async () => {
    ready(row)
    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows: [{ ...row, name: 'Resultados', items: [{ ...item, id: 'sx:9', name: 'Achado' }] }] })
    render(<AddonShelf onPlay={vi.fn()} />)
    const input = await screen.findByLabelText('Buscar nos addons')
    fireEvent.change(input, { target: { value: 'a' } })
    expect(searchAddons).not.toHaveBeenCalled()
    fireEvent.change(input, { target: { value: 'achado' } })
    expect(await screen.findByRole('button', { name: 'Abrir Achado' })).toBeInTheDocument()
    expect(searchAddons).toHaveBeenCalledWith('achado', expect.any(AbortSignal))

    vi.mocked(searchAddons).mockResolvedValue({ ok: true, rows: [] })
    fireEvent.change(input, { target: { value: 'nada disso' } })
    expect(await screen.findByText('Nenhum addon encontrou “nada disso”.')).toBeInTheDocument()

    vi.mocked(searchAddons).mockRejectedValue(new Error('HTTP 500'))
    fireEvent.change(input, { target: { value: 'erro aqui' } })
    expect(await screen.findByText('Nenhum addon encontrou “erro aqui”.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Limpar busca nos addons' }))
    expect(await screen.findByText('Destaques')).toBeInTheDocument()
  })

  it('abre a ficha do filme e pede as fontes do título', async () => {
    ready(row)
    vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: true, meta: { ...item, background: 'https://img.exemplo.invalid/fundo.jpg', videos: [] } })
    const onPlay = vi.fn()
    render(<AddonShelf onPlay={onPlay} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Filme <i>Um</i>' }))

    const dialog = await screen.findByRole('dialog', { name: 'Detalhes de Filme <i>Um</i>' })
    expect(dialog).toHaveTextContent('2024 · IMDb 7.5 · Drama')
    const sources = await screen.findByTestId('addon-sources')
    expect(sources).toHaveAttribute('data-type', 'movie')
    expect(sources).toHaveAttribute('data-id', 'sx:1')
    expect(sources).toHaveAttribute('data-title', 'Filme <i>Um</i>|movie')
    fireEvent.click(screen.getByRole('button', { name: 'stub fonte' }))
    expect(onPlay).toHaveBeenCalledWith({ id: 'stub' }, undefined)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('em série, escolhe temporada e episódio antes de pedir as fontes', async () => {
    const series = { ...item, id: 'sx:9', type: 'series', name: 'Série Nove', poster: '' }
    ready({ ...row, type: 'series' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [series] })
    vi.mocked(fetchAddonMeta).mockResolvedValue({
      ok: true,
      meta: {
        ...series,
        videos: [
          { id: 'sx:9:2:1', title: '', season: 2, episode: 1, released: '', thumbnail: '' },
          { id: 'sx:9:1:2', title: 'Segundo', season: 1, episode: 2, released: '', thumbnail: '' },
          { id: 'sx:9:1:1', title: 'Piloto', season: 1, episode: 1, released: '', thumbnail: '' },
          { id: 'sx:9:0:1', title: 'Extra', season: 0, episode: 1, released: '', thumbnail: '' },
        ],
      },
    })
    render(<AddonShelf onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Série Nove' }))

    expect(await screen.findByText('Piloto')).toBeInTheDocument()
    expect(screen.queryByTestId('addon-sources')).not.toBeInTheDocument()
    expect(screen.getAllByRole('listitem').map(node => node.textContent)).toEqual(['1Piloto', '2Segundo'])
    expect(screen.getByRole('button', { name: 'Especiais' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'T2' }))
    fireEvent.click(await screen.findByText('Episódio 1'))
    const sources = await screen.findByTestId('addon-sources')
    expect(sources).toHaveAttribute('data-id', 'sx:9:2:1')
    expect(sources).toHaveAttribute('data-title', 'Série Nove · T2E1|episode')
  })

  it('canal ao vivo toca como ao vivo e lista os programas anteriores (catch-up)', async () => {
    const channel = { ...item, id: 'lista:0123456789:tv:abcdef0123456789', type: 'tv', name: 'Canal Um', poster: '' }
    ready({ ...row, type: 'tv' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [channel] })
    vi.mocked(fetchAddonMeta).mockResolvedValue({
      ok: true,
      meta: {
        ...channel,
        videos: [
          { id: `${channel.id}:cu:1800000000:60`, title: 'Jornal da Manhã', season: null, episode: null, released: '2027-01-15T08:00:00Z', thumbnail: '' },
          { id: `${channel.id}:cu:1799990000:30`, title: 'Sem hora', season: null, episode: null, released: 'nada', thumbnail: '' },
        ],
      },
    })
    render(<AddonShelf onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Canal Um' }))
    const live = await screen.findByTestId('addon-sources')
    expect(live).toHaveAttribute('data-id', channel.id)
    expect(live).toHaveAttribute('data-title', 'Canal Um|live')
    expect(await screen.findByText('Programas anteriores')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Jornal da Manhã'))
    const past = await screen.findByTestId('addon-sources')
    expect(past).toHaveAttribute('data-id', `${channel.id}:cu:1800000000:60`)
    expect(past).toHaveAttribute('data-title', 'Canal Um · Jornal da Manhã|episode')
    fireEvent.click(screen.getByText('Agora'))
    expect(await screen.findByTestId('addon-sources')).toHaveAttribute('data-id', channel.id)
  })

  it('ADD-23: mostra só as fileiras da seção escolhida e avisa o Cinema do que existe', async () => {
    const anime = { ...row, type: 'anime', id: 'em-alta', name: 'Em alta', section: 'anime' }
    const movies = { ...row, section: 'movie' }
    const sections = [{ id: 'anime', label: 'Animes', description: 'Animação japonesa.', rows: 1 }]
    vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs: [movies, anime], sections })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [item], has_more: false })
    const onCatalogs = vi.fn()
    const { rerender, container } = render(<AddonShelf onPlay={vi.fn()} onCatalogs={onCatalogs} />)

    // Sem seção: as duas fileiras, cada uma com o rótulo do seu tipo.
    expect(await screen.findByText('Animes · Addon Um')).toBeInTheDocument()
    expect(screen.getByText('Filmes · Addon Um')).toBeInTheDocument()
    expect(onCatalogs).toHaveBeenCalledWith([movies, anime], sections)

    rerender(<AddonShelf onPlay={vi.fn()} onCatalogs={onCatalogs} section="anime" />)
    expect(screen.getByText('Animes · Addon Um')).toBeInTheDocument()
    expect(screen.queryByText('Filmes · Addon Um')).not.toBeInTheDocument()

    // Seção que os addons não têm: a prateleira some e fica o catálogo próprio.
    rerender(<AddonShelf onPlay={vi.fn()} onCatalogs={onCatalogs} section="novela" />)
    expect(container).toBeEmptyDOMElement()
    // A resposta das fileiras é avisada uma vez; trocar de seção não a repete.
    expect(onCatalogs).toHaveBeenCalledTimes(1)
    expect(fetchAddonCatalogs).toHaveBeenCalledTimes(1)
  })

  it('ADD-23: servidor antigo, sem seções, avisa a lista vazia', async () => {
    ready(row)
    const onCatalogs = vi.fn()
    render(<AddonShelf onPlay={vi.fn()} onCatalogs={onCatalogs} />)
    await screen.findByText('Destaques')
    expect(onCatalogs).toHaveBeenCalledWith([row], [])
  })

  it('ADD-23: abre doze fileiras e guarda o resto atrás de "Mostrar mais"', async () => {
    const many = Array.from({ length: 14 }, (_, index) => ({ ...row, id: `fileira-${index}`, name: `Fileira ${index}`, section: 'movie' }))
    const anime = { ...row, type: 'anime', id: 'em-alta', name: 'Em alta', section: 'anime' }
    vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs: [...many, anime] })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [item], has_more: false })
    const { rerender } = render(<AddonShelf onPlay={vi.fn()} />)

    await screen.findByText('Fileira 11')
    expect(screen.queryByText('Fileira 12')).not.toBeInTheDocument()
    // Só as fileiras abertas pedem itens ao addon.
    await waitFor(() => expect(fetchAddonCatalog).toHaveBeenCalledTimes(12))
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar mais 3 fileiras' }))
    expect(await screen.findByText('Fileira 13')).toBeInTheDocument()
    expect(screen.getByText('Em alta')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /mostrar mais/i })).not.toBeInTheDocument()

    // Trocar de seção recolhe: voltar a "Tudo" mostra as doze de novo.
    rerender(<AddonShelf onPlay={vi.fn()} section="anime" />)
    expect(screen.queryByText('Fileira 0')).not.toBeInTheDocument()
    rerender(<AddonShelf onPlay={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Mostrar mais 3 fileiras' })).toBeInTheDocument()
  })

  it('ADD-23: com uma fileira escondida, o botão fala no singular', async () => {
    const many = Array.from({ length: 13 }, (_, index) => ({ ...row, id: `fileira-${index}`, name: `Fileira ${index}` }))
    ready(...many)
    render(<AddonShelf onPlay={vi.fn()} />)
    expect(await screen.findByRole('button', { name: 'Mostrar mais 1 fileira' })).toBeInTheDocument()
  })

  it('ADD-23: título de tipo de seção espera a ficha para ser série ou filme', async () => {
    const anime = { ...item, id: 'kitsu:1', type: 'anime', name: 'Anime Um', poster: '' }
    const film = { ...item, id: 'kitsu:2', type: 'anime', name: 'Anime, o Filme', poster: '' }
    ready({ ...row, type: 'anime', section: 'anime' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [anime, film] })
    let release: (value: { ok: boolean; meta: never }) => void = () => undefined
    vi.mocked(fetchAddonMeta).mockReturnValueOnce(new Promise(resolve => { release = resolve }))
    render(<AddonShelf onPlay={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Anime Um' }))
    // Sem a ficha ainda não se sabe: nem episódios, nem fontes pedidas à toa.
    expect(screen.getByText('Anime · addon')).toBeInTheDocument()
    expect(screen.queryByTestId('addon-sources')).not.toBeInTheDocument()
    await act(async () => {
      release({ ok: true, meta: { ...anime, videos: [{ id: 'kitsu:1:1', title: 'Piloto', season: 1, episode: 1, released: '', thumbnail: '' }] } as never })
    })
    // Com episódios é série: escolhe o episódio antes de pedir as fontes.
    expect(await screen.findByText('Piloto')).toBeInTheDocument()
    expect(screen.queryByTestId('addon-sources')).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Piloto'))
    expect(await screen.findByTestId('addon-sources')).toHaveAttribute('data-id', 'kitsu:1:1')
    fireEvent.click(screen.getByRole('button', { name: 'Fechar título' }))

    // Sem episódios (ou sem ficha) é filme: as fontes são do próprio título.
    vi.mocked(fetchAddonMeta).mockRejectedValueOnce(new Error('sem ficha'))
    fireEvent.click(screen.getByRole('button', { name: 'Abrir Anime, o Filme' }))
    const sources = await screen.findByTestId('addon-sources')
    expect(sources).toHaveAttribute('data-id', 'kitsu:2')
    expect(sources).toHaveAttribute('data-title', 'Anime, o Filme|movie')
    expect(screen.queryByText('Episódios')).not.toBeInTheDocument()
  })

  it('abre a ficha do título escolhido na busca geral, antes ou depois de montar', async () => {
    // Antes de montar, e antes de as fileiras chegarem: a ficha abre sozinha.
    let release: (value: { ok: boolean; catalogs: AddonCatalogRow[] }) => void = () => undefined
    vi.mocked(fetchAddonCatalogs).mockReturnValue(new Promise(resolve => { release = resolve }))
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [item], has_more: false })
    vi.mocked(fetchAddonMeta).mockResolvedValue({ ok: false, meta: null })
    const wanted = { ...item, id: 'tt9', name: 'Achado na Busca' }
    openAddonTitle(wanted)
    const onPlay = vi.fn()
    render(<AddonShelf onPlay={onPlay} />)

    expect(await screen.findByRole('dialog', { name: 'Detalhes de Achado na Busca' })).toBeInTheDocument()
    expect(await screen.findByTestId('addon-sources')).toHaveAttribute('data-id', 'tt9')
    // O pedido foi consumido: outra visita ao Cinema não reabre a ficha.
    expect(peekAddonTitle()).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'stub fonte' }))
    expect(onPlay).toHaveBeenCalledWith({ id: 'stub' }, undefined)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    // Já em tela, com as fileiras: o evento abre a ficha do novo título.
    await act(async () => { release({ ok: true, catalogs: [row] }) })
    await screen.findByText('Destaques')
    act(() => { openAddonTitle({ ...item, id: 'tt10', name: 'Outro Achado' }) })
    expect(await screen.findByRole('dialog', { name: 'Detalhes de Outro Achado' })).toBeInTheDocument()
    expect(peekAddonTitle()).toBeNull()
  })

  it('numa seção sem fileira de addon, a ficha pedida pela busca ainda abre', async () => {
    ready({ ...row, section: 'movie' })
    render(<AddonShelf onPlay={vi.fn()} section="novela" />)
    await waitFor(() => expect(fetchAddonCatalogs).toHaveBeenCalled())
    act(() => { openAddonTitle({ ...item, id: 'tt11', name: 'Novela Achada' }) })
    expect(await screen.findByRole('dialog', { name: 'Detalhes de Novela Achada' })).toBeInTheDocument()
    expect(screen.queryByText('Dos seus addons')).not.toBeInTheDocument()
  })

  it('airedAt mostra dia e hora locais e ignora data inválida', () => {
    expect(airedAt('2027-01-15T08:00:00Z')).toMatch(/\d{2}:\d{2}$/)
    expect(airedAt('nada')).toBe('')
  })

  it('avisa quando a série não tem episódios e fecha por Esc, botão e fundo', async () => {
    const series = { ...item, id: 'sx:9', type: 'series', name: 'Série Nove' }
    ready({ ...row, type: 'series' })
    vi.mocked(fetchAddonCatalog).mockResolvedValue({ ok: true, items: [series, item] })
    vi.mocked(fetchAddonMeta).mockResolvedValueOnce({ ok: true, meta: { ...series, videos: [] } })
    render(<AddonShelf onPlay={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir Série Nove' }))
    expect(await screen.findByText('O addon não listou episódios desta série.')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    vi.mocked(fetchAddonMeta).mockRejectedValue(new Error('HTTP 502'))
    fireEvent.click(screen.getByRole('button', { name: 'Abrir Filme <i>Um</i>' }))
    expect(await screen.findByTestId('addon-sources')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Fechar título' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Abrir Filme <i>Um</i>' }))
    await screen.findByRole('dialog')
    await act(async () => { fireEvent.mouseDown(screen.getByRole('dialog').parentElement!) })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('pede a capa http pelo proxy de imagens e a https direto', async () => {
    ready(row)
    vi.mocked(fetchAddonCatalog).mockResolvedValue({
      ok: true,
      items: [item, { ...item, id: 'sx:2', name: 'Filme Http', poster: 'http://img.exemplo.invalid/dois.jpg' }],
      has_more: false,
    })
    const { container } = render(<AddonShelf onPlay={vi.fn()} />)
    await waitFor(() => expect(container.querySelectorAll('img').length).toBe(2))
    const sources = Array.from(container.querySelectorAll('img')).map(image => image.getAttribute('src'))
    expect(sources).toEqual([
      'https://img.exemplo.invalid/um.jpg',
      '/api/logo-proxy?url=http%3A%2F%2Fimg.exemplo.invalid%2Fdois.jpg',
    ])
  })
})
