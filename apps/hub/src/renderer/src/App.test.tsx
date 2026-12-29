import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { fetchAddonStreams, apiProbe, fetchAddonCatalogs, fetchBackendState, fetchCategories, fetchChannelGroups, fetchCategoryBrands, fetchVodSources, lookupChannelGroups, fetchVodMovies, fetchVodSummary } from '@/api/client'
import type { AddonItem } from '@/api/client'
import type { Category, Channel, ChannelGroup, ChannelVariant, VodSeries } from '@/types'
import { useAppContext } from '@/context/AppContext'
import { takeAddonTitle, takeSeries } from '@/lib/cinemaIntent'
import { channelToGroup } from '@/lib/groups'

vi.mock('@/api/client', () => ({
  fetchTracking: () => Promise.resolve({ ok: true, services: [] }),
  apiProbe: vi.fn().mockResolvedValue({ ok: true }),
  isServerStream: () => false,
  fetchBackendState: vi.fn(),
  fetchCategories: vi.fn(),
  fetchChannelGroups: vi.fn(),
  fetchCategoryBrands: vi.fn(),
  fetchGuide: vi.fn().mockResolvedValue({ ok: true, ready: true, guide: {} }),
  fetchPreferences: vi.fn().mockRejectedValue(new Error('sem rota')),
  savePreferences: vi.fn(),
  lookupChannelGroups: vi.fn().mockResolvedValue({}),
  fetchVodSources: vi.fn(),
  fetchVodMovies: vi.fn(),
  fetchVodSeries: vi.fn(),
  fetchVodRecordings: vi.fn(),
  fetchVodSummary: vi.fn(),
  fetchAddonCatalogs: vi.fn(),
  fetchAddonStreams: vi.fn(),
  apiBase: () => '',
}))

function channel(id: string, title: string): Channel {
  return {
    id,
    title,
    url: `http://example.test/${id}.m3u8`,
    logo: '',
    group: 'Geral',
    source: 'test',
    quality: 'HD',
    tvg_id: id,
  }
}

function groupOf(id: string, title: string): ChannelGroup {
  return channelToGroup(channel(id, title))
}

const categories: Category[] = [
  { slug: 'destaque', title: 'Destaque', count: 1 },
  { slug: 'esportes', title: 'Esportes', count: 1 },
  { slug: 'todos', title: 'Todos', count: 2 },
]

vi.mock('@/components/Sidebar', () => ({
  SYSTEM_SLUGS: ['__hub__', '__operations__', '__stats__', '__debug__', '__settings__', '__profile__'],
  default: ({ categories, onSelectCategory, onSearch, onClearHistory, nowPlaying }: {
    categories: Category[]
    onSelectCategory: (slug: string) => void
    onSearch: () => void
    onClearHistory?: () => void
    nowPlaying: Channel | null
  }) => (
    <aside aria-label="sidebar mock">
      <button onClick={onSearch}>Open search</button>
      <button onClick={onClearHistory}>Clear history</button>
      {nowPlaying && <div>Now: {nowPlaying.title}</div>}
      {categories.map(category => (
        <button key={category.slug} data-testid={`menu-${category.slug}`} data-count={category.count} onClick={() => onSelectCategory(category.slug)}>
          {category.title}
        </button>
      ))}
      <button onClick={() => onSelectCategory('__stats__')}>Stats</button>
      <button onClick={() => onSelectCategory('__operations__')}>Operations</button>
      <button onClick={() => onSelectCategory('__debug__')}>Debug</button>
      <button onClick={() => onSelectCategory('__settings__')}>Settings</button>
      <button onClick={() => onSelectCategory('__profile__')}>Profile</button>
    </aside>
  ),
}))

vi.mock('@/components/Hero', () => ({
  default: ({ channel, onPlay }: { channel: Channel; onPlay: (channel: Channel, mode?: 'inline' | 'mpv') => void }) => (
    <button onClick={() => onPlay(channel, 'inline')}>Hero {channel.title}</button>
  ),
}))

vi.mock('@/components/CategoryRow', () => ({
  default: ({ category, groups, onPlay }: { category: Category; groups: ChannelGroup[]; onPlay: (channel: Channel) => void }) => (
    <section aria-label={`row ${category.slug}`}>
      <div>{category.title}</div>
      {groups.map(group => (
        <button key={group.key} onClick={() => onPlay(group.primary)}>{group.display_name}</button>
      ))}
    </section>
  ),
}))

vi.mock('@/components/VideoPlayer', () => ({
  default: ({ channel, variants, onPlay, onClose, onZap, onLastChannel, onToggleMinimize, minimized, neighbours }: {
    channel: Channel
    variants?: ChannelVariant[]
    onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
    neighbours?: ChannelGroup[]
    onClose: () => void
    onZap?: (direction: 1 | -1) => void
    onLastChannel?: () => void
    onToggleMinimize?: () => void
    minimized?: boolean
  }) => (
    <div role="dialog" aria-label={`Player mock ${channel.title}`} data-minimized={minimized ? 'true' : 'false'}>
      <span>Progresso {channel.progress_key}</span>
      {variants && <button onClick={() => onPlay(variants.find(v => v.id !== channel.id)!, 'inline', variants)}>Source failed</button>}
      <button onClick={onClose}>Close player</button>
      {onZap && <button onClick={() => onZap(1)}>Zap next</button>}
      {onZap && <button onClick={() => onZap(-1)}>Zap previous</button>}
      {onLastChannel && <button onClick={onLastChannel}>Last channel</button>}
      <button onClick={onToggleMinimize}>Toggle mini</button>
      {neighbours && <span>Vizinhos {neighbours.map(group => group.display_name).join(', ')}</span>}
    </div>
  ),
}))

vi.mock('@/components/SearchOverlay', () => ({
  default: ({ onClose, onPlay, onOpenSeries, onOpenAddonTitle }: {
    onClose: () => void
    onPlay: (channel: Channel) => void
    onOpenSeries?: (series: VodSeries) => void
    onOpenAddonTitle?: (item: AddonItem) => void
  }) => (
    <div role="dialog" aria-label="Search mock">
      <button onClick={() => onPlay(channel('search', 'Busca Canal'))}>Play search</button>
      <button onClick={() => onOpenSeries?.({ id: 's1', title: 'Série Achada' } as VodSeries)}>Open series</button>
      <button onClick={() => onOpenAddonTitle?.({
        id: 'tt1', type: 'movie', name: 'Filme do Addon', poster: '', poster_shape: 'poster',
        background: '', release_info: '', genres: [], description: '', imdb_rating: '', runtime: '',
      })}>Open addon title</button>
      <button onClick={onClose}>Close search</button>
    </div>
  ),
}))

vi.mock('@/components/TitleBar', () => ({
  default: ({ nowPlaying, onSearch }: { nowPlaying?: Channel | null; onSearch?: () => void }) => (
    <header>
      <button onClick={onSearch}>Title search</button>
      {nowPlaying && <span>Title playing {nowPlaying.title}</span>}
    </header>
  ),
}))

vi.mock('@/components/OperationsPanel', () => ({
  default: ({ onPlaylistUpdated, backendError, tab }: {
    onPlaylistUpdated?: () => void
    backendError?: string | null
    tab?: string
  }) => (
    <div>
      <button onClick={onPlaylistUpdated}>Operations panel</button>
      {tab && tab !== 'overview' && <span>Operations tab {tab}</span>}
      {backendError && <div role="alert">{backendError}</div>}
    </div>
  ),
}))

vi.mock('@/components/DebugPanel', () => ({ default: () => <div>Debug panel</div> }))
vi.mock('@/components/PlaylistsPanel', () => ({ default: () => <div>Playlists panel</div> }))
vi.mock('@/components/SettingsPanel', () => ({ default: () => <div>Settings panel</div> }))
vi.mock('@/components/ProfilePanel', () => ({ default: () => <div>Profile panel</div> }))
vi.mock('@/components/StatsPanel', () => ({ default: () => <div>Stats panel</div> }))
vi.mock('@/components/LivePanel', () => ({
  default: ({ categories, onNavigate, onPlay, onGroupsChange }: {
    categories: Category[]
    onNavigate: (slug: string) => void
    onPlay: (channel: Channel) => void
    onGroupsChange?: (groups: ChannelGroup[]) => void
  }) => (
    <div>
      <span>Live panel {categories.map(category => category.slug).join(',')}</span>
      <button onClick={() => onNavigate('esportes')}>Live esportes</button>
      <button onClick={() => {
        onGroupsChange?.([groupOf('guia-a', 'Guia A'), groupOf('guia-b', 'Guia B')])
        onPlay(channel('guia-a', 'Guia A'))
      }}
      >
        Live play
      </button>
    </div>
  ),
}))
// Um texto marca a tela. O teste que precisa provar o que o App liga ao painel
// pede o de verdade (`cinema.real`).
const cinema = vi.hoisted(() => ({ real: false }))
vi.mock('@/components/CinemaPanel', async importOriginal => {
  const real = await importOriginal<typeof import('@/components/CinemaPanel')>()
  const Panel = real.default
  return { ...real, default: (props: React.ComponentProps<typeof Panel>) => cinema.real ? <Panel {...props} /> : <div>Cinema panel</div> }
})
vi.mock('@/components/HubPanel', () => ({
  VERSION: '0.0.0',
  // Lê o favorito pelo contexto, como o ChannelCard real.
  default: function HubMock({ onNavigate, onPlay, history = [], favorites = [] }: {
    onNavigate: (slug: string) => void
    onPlay?: (channel: Channel) => void
    history?: Channel[]
    favorites?: ChannelGroup[]
  }) {
    const { isFavorite, toggleFavorite } = useAppContext()
    return (
      <div>
        <button onClick={() => onNavigate('destaque')}>Abrir biblioteca pelo Hub</button>
        <span>Hub recentes {history.length}</span>
        <span>Hub favoritos {favorites.length}</span>
        {favorites.map(group => (
          <button key={group.key} onClick={() => onPlay?.(group.primary)}>Tocar {group.display_name}</button>
        ))}
        {history.map(item => {
          const group = channelToGroup(item)
          return (
            <button key={item.id} aria-pressed={isFavorite(group)} onClick={() => toggleFavorite(group)}>
              Favoritar {item.title}
            </button>
          )
        })}
      </div>
    )
  },
}))

describe('App', () => {
  beforeEach(async () => {
    // O teste anterior pode ter saído com o player aberto; o histórico ainda volta.
    await waitFor(() => expect((window.history.state as { layer?: number } | null)?.layer ?? 0).toBe(0))
    vi.resetAllMocks()
    // A rota vive no hash; sem isto um teste começa onde o anterior parou.
    window.history.replaceState(null, '', '#/hub')
    localStorage.clear()
    window.electron = {
      mpvCheck: vi.fn().mockResolvedValue({ available: true }),
    } as Window['electron']
    vi.mocked(fetchBackendState).mockResolvedValue({
      ok: true,
      dashboard: '/tmp/dashboard',
      hls_proxy: true,
      mpv: { running: false, socket: '' },
    })
    vi.mocked(fetchCategories).mockResolvedValue({ ok: true, categories })
    vi.mocked(fetchChannelGroups).mockImplementation(async opts => ({
      ok: true,
      total: 1,
      offset: opts.offset ?? 0,
      limit: opts.limit ?? 40,
      groups: [groupOf(opts.category ?? 'generic', `${opts.category ?? 'Generic'} Canal`)],
    }))
    vi.mocked(fetchCategoryBrands).mockResolvedValue({ ok: true, category: '', brands: [] })
    vi.mocked(apiProbe).mockResolvedValue({ ok: true })
    cinema.real = false
  })

  it('mantém a biblioteca ocupada até o boot e recupera do erro para a lista vazia na web', async () => {
    const user = userEvent.setup()
    delete window.electron
    window.history.replaceState(null, '', '#/live/__favorites__')
    let reject!: (error: Error) => void
    vi.mocked(fetchBackendState).mockImplementationOnce(() => new Promise((_, fail) => { reject = fail }))
    render(<App />)
    const main = screen.getByRole('main', { name: 'Biblioteca IPTV' })
    await waitFor(() => expect(fetchBackendState).toHaveBeenCalledOnce())
    expect(main).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByText('Nenhum favorito ainda')).toBeNull()
    await act(async () => reject(new Error('Backend incompatível: versão de teste')))
    expect(await screen.findByText('Backend indisponível')).toBeVisible()
    expect(screen.queryByText('Abrir Operações')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('Nenhum favorito ainda')).toBeVisible()
    expect(main).toHaveAttribute('aria-busy', 'false')
    expect(screen.queryByText('Backend indisponível')).toBeNull()
    await user.click(screen.getByText('Explorar canais'))
    expect(window.location.hash).toBe('#/live/destaque')
  })

  it('o menu e o título da categoria mostram o total da lista aberta', async () => {
    window.history.replaceState(null, '', '#/live/esportes')
    vi.mocked(fetchCategories).mockResolvedValue({ ok: true, categories: categories.map(item => ({ ...item, count: 109 })) })
    vi.mocked(fetchChannelGroups).mockResolvedValue({ ok: true, total: 141, offset: 0, limit: 60, groups: [groupOf('esportes', 'Canal')] })
    render(<App />)
    const heading = await screen.findByRole('heading', { level: 2, name: 'Esportes' }, { timeout: 4000 })
    expect(heading.nextElementSibling).toHaveTextContent(/^141$/)
    expect(screen.getByTestId('menu-esportes')).toHaveAttribute('data-count', '141')
    // As outras categorias não foram abertas: ficam com o próprio número.
    expect(screen.getByTestId('menu-todos')).toHaveAttribute('data-count', '109')
  })

  it('carrega categorias sem hero, abre player pelo card e fecha pelo Escape', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('button', { name: /abrir biblioteca pelo hub/i }))

    const card = await screen.findByRole(
      'button',
      { name: /assistir destaque canal/i },
      { timeout: 4000 },
    )
    expect(screen.queryByRole('button', { name: /hero/i })).not.toBeInTheDocument()

    await user.click(card)
    expect(screen.getByRole('dialog', { name: /player mock destaque canal/i })).toBeInTheDocument()
    expect(screen.getByText(/title playing destaque canal/i)).toBeInTheDocument()

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: /player mock/i })).not.toBeInTheDocument()
  })

  it('mantém somente uma consulta de estado durante o bootstrap', async () => {
    render(<App />)

    await waitFor(() => expect(fetchCategories).toHaveBeenCalledTimes(1))
    expect(fetchBackendState).toHaveBeenCalledTimes(1)
  })

  it('aborta a consulta de bootstrap ao desmontar', async () => {
    let capturedSignal: AbortSignal | undefined
    vi.mocked(fetchBackendState).mockImplementation((signal?: AbortSignal) => new Promise((_resolve, reject) => {
      capturedSignal = signal
      signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
    }))

    const view = render(<App />)
    await waitFor(() => expect(capturedSignal).toBeDefined())
    view.unmount()

    expect(capturedSignal?.aborted).toBe(true)
  })

  it('não habilita controles e explica quando a porta usa backend antigo', async () => {
    const user = userEvent.setup()
    vi.mocked(fetchBackendState).mockRejectedValue(new Error(
      'Backend incompatível: feche a versão antiga que ocupa a porta 8472 e abra o app novamente',
    ))

    render(<App />)
    await user.click(screen.getByRole('button', { name: /operations/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Backend incompatível')
    expect(fetchCategories).not.toHaveBeenCalled()
  })

  it('abre busca por atalhos e reproduz resultado da busca', async () => {
    const user = userEvent.setup()
    render(<App />)

    await waitFor(() => expect(screen.getByRole('main', { name: /biblioteca iptv/i })).toBeInTheDocument())

    await user.keyboard('/')
    expect(screen.getByRole('dialog', { name: /search mock/i })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /play search/i }))
    expect(screen.getByRole('dialog', { name: /player mock busca canal/i })).toBeInTheDocument()
  })

  it('navega para seções de sistema e recalcula categorias após refresh', async () => {
    const user = userEvent.setup()
    render(<App />)

    const sidebar = await screen.findByRole('complementary', { name: /sidebar mock/i })
    await user.click(within(sidebar).getByRole('button', { name: 'Operations' }))
    await user.click(await screen.findByRole('button', { name: /operations panel/i }))
    await waitFor(() => expect(fetchCategories).toHaveBeenCalledTimes(2))

    // Estatísticas mora na aba de Operações; o slug antigo abre direto nela.
    await user.click(within(sidebar).getByRole('button', { name: 'Stats' }))
    expect(screen.getByText('Operations tab stats')).toBeInTheDocument()
    expect(window.location.hash).toBe('#/operations/stats')

    await user.click(within(sidebar).getByRole('button', { name: 'Debug' }))
    expect(await screen.findByText('Debug panel')).toBeInTheDocument()

    await user.click(within(sidebar).getByRole('button', { name: 'Settings' }))
    expect(await screen.findByText('Settings panel')).toBeInTheDocument()

    await user.click(within(sidebar).getByRole('button', { name: 'Profile' }))
    expect(await screen.findByText('Profile panel')).toBeInTheDocument()

    await user.click(within(sidebar).getByRole('button', { name: 'Destaque' }))
  })

  it('zapeia pela grade, volta ao último canal e mantém atalhos com o mini-player', async () => {
    const user = userEvent.setup()
    vi.mocked(fetchChannelGroups).mockImplementation(async () => ({
      ok: true,
      total: 2,
      offset: 0,
      limit: 60,
      groups: [groupOf('a', 'Alfa Canal'), groupOf('b', 'Beta Canal')],
    }))
    render(<App />)
    await user.click(screen.getByRole('button', { name: /abrir biblioteca pelo hub/i }))
    await user.click(await screen.findByRole('button', { name: /assistir alfa canal/i }, { timeout: 4000 }))
    expect(screen.getByRole('dialog', { name: /player mock alfa canal/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Last channel' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Zap next' }))
    expect(screen.getByRole('dialog', { name: /player mock beta canal/i })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Zap next' }))
    expect(screen.getByRole('dialog', { name: /player mock alfa canal/i })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Zap previous' }))
    expect(screen.getByRole('dialog', { name: /player mock beta canal/i })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Last channel' }))
    expect(screen.getByRole('dialog', { name: /player mock alfa canal/i })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Toggle mini' }))
    expect(screen.getByRole('dialog', { name: /player mock/i })).toHaveAttribute('data-minimized', 'true')
    await user.keyboard('/')
    expect(screen.getByRole('dialog', { name: /search mock/i })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: /search mock/i })).not.toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog', { name: /player mock/i })).toBeInTheDocument()
    await user.keyboard('{Control>}k{/Control}')
    expect(screen.getByRole('dialog', { name: /search mock/i })).toBeInTheDocument()
  })

  it('não pré-busca categorias no boot e carrega só a aberta', async () => {
    const user = userEvent.setup()
    render(<App />)
    await waitFor(() => expect(fetchCategories).toHaveBeenCalled())
    await new Promise(resolve => setTimeout(resolve, 400))
    expect(fetchChannelGroups).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: /abrir biblioteca pelo hub/i }))
    await waitFor(() => expect(fetchChannelGroups).toHaveBeenCalledWith(expect.objectContaining({ category: 'destaque' })))
    expect(vi.mocked(fetchChannelGroups).mock.calls.every(call => call[0].category === 'destaque')).toBe(true)
  })

  it('mantém o mesmo estado quando o poll do backend não mudou', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      render(<App />)
      await waitFor(() => expect(fetchCategories).toHaveBeenCalled())
      await act(async () => { await vi.advanceTimersByTimeAsync(10_500) })
      expect(fetchBackendState).toHaveBeenCalledTimes(2)
      expect(screen.getByText('Hub recentes 0')).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('favoritos e recentes vazios mostram estado vazio e voltam à biblioteca', async () => {
    const user = userEvent.setup()
    window.history.replaceState(null, '', '#/live/__favorites__')
    render(<App />)
    expect(await screen.findByText('Nenhum favorito ainda')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Explorar canais' }))
    expect(window.location.hash).toBe('#/live/destaque')

    window.history.replaceState(null, '', '#/live/__history__')
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    expect(await screen.findByText('Nada assistido ainda')).toBeInTheDocument()
  })

  it('favoritos e recentes salvos viram fileiras tocáveis', async () => {
    const user = userEvent.setup()
    const fav = channel('fav', 'Favorito Canal')
    localStorage.setItem('iptv_library_v2', JSON.stringify({
      updatedAt: 1,
      favorites: [{ key: 'fav', channel: fav, addedAt: 1 }],
      history: [channel('rec', 'Recente Canal')],
      vodProgress: {},
    }))
    vi.mocked(lookupChannelGroups).mockResolvedValue({})
    window.history.replaceState(null, '', '#/live/__favorites__')
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Favorito Canal' }))
    expect(screen.getByRole('dialog', { name: /player mock favorito canal/i })).toBeInTheDocument()

    window.history.replaceState(null, '', '#/live/__history__')
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    expect(await screen.findByRole('region', { name: 'row __history__' })).toBeInTheDocument()
  })

  it('filme salvo toca com as fontes atuais do catálogo, não com a URL guardada', async () => {
    const user = userEvent.setup()
    const saved = { ...channel('vod_a', 'Filme Salvo'), catalog: { kind: 'movie' } } as Channel
    localStorage.setItem('iptv_library_v2', JSON.stringify({
      updatedAt: 1, favorites: [], history: [saved], vodProgress: {},
    }))
    vi.mocked(lookupChannelGroups).mockResolvedValue({})
    vi.mocked(fetchVodSources).mockResolvedValue({ ok: true, items: [
      { id: 'vod_b', title: 'Filme Salvo', url: 'http://example.test/novo.mp4', source: 'b' },
      { id: 'vod_c', title: 'Filme Salvo', url: 'http://example.test/reserva.mp4', source: 'c' },
    ] })
    window.history.replaceState(null, '', '#/live/__history__')
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Filme Salvo' }))
    expect(await screen.findByRole('dialog', { name: /player mock filme salvo/i })).toBeInTheDocument()
    expect(fetchVodSources).toHaveBeenCalledWith('vod_a', expect.any(AbortSignal))
    // A entrada antiga dá lugar à fonte que tocou: um filme, um card.
    await waitFor(() => {
      const { history } = JSON.parse(localStorage.getItem('iptv_library_v2') ?? '{}') as { history: Channel[] }
      expect(history.map(item => item.url)).toEqual(['http://example.test/novo.mp4'])
    })
  })

  it('resposta atrasada de um filme salvo não toma o player de outro título', async () => {
    const user = userEvent.setup()
    const movie = { ...channel('vod_a', 'Filme Lento'), catalog: { kind: 'movie' } } as Channel
    localStorage.setItem('iptv_library_v2', JSON.stringify({
      updatedAt: 1, favorites: [], history: [movie, channel('canal', 'Canal Vivo')], vodProgress: {},
    }))
    vi.mocked(lookupChannelGroups).mockResolvedValue({})
    let answer: (value: Awaited<ReturnType<typeof fetchVodSources>>) => void = () => {}
    vi.mocked(fetchVodSources).mockReturnValue(new Promise(resolve => { answer = resolve }))
    window.history.replaceState(null, '', '#/live/__history__')
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Filme Lento' }))
    await user.click(screen.getByRole('button', { name: 'Canal Vivo' }))
    expect(await screen.findByRole('dialog', { name: /player mock canal vivo/i })).toBeInTheDocument()
    await act(async () => answer({ ok: true, items: [{ id: 'vod_b', title: 'Filme Lento', url: 'http://example.test/b.mp4', source: 'b' }] }))
    expect(screen.getByRole('dialog', { name: /player mock canal vivo/i })).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: /player mock filme lento/i })).not.toBeInTheDocument()
  })

  it('continuar assistindo no Cinema também busca as fontes atuais', async () => {
    const user = userEvent.setup()
    const saved = { ...channel('vod_a', 'Filme Pela Metade'), catalog: { kind: 'movie' } } as Channel
    localStorage.setItem('iptv_library_v2', JSON.stringify({
      updatedAt: 1, favorites: [], history: [],
      vodProgress: { vod_a: { channel: saved, position: 900, duration: 6000, updatedAt: 1 } },
    }))
    vi.mocked(fetchVodSources).mockResolvedValue({ ok: true, items: [
      { id: 'vod_b', title: 'Filme Pela Metade', url: 'http://example.test/novo.mp4', source: 'b' },
    ] })
    vi.mocked(fetchVodSummary).mockResolvedValue({
      ok: true, available: false, movies: 0, series: 0, recordings: 0, episodes: 0, countries: [], genres: [],
    })
    vi.mocked(fetchAddonCatalogs).mockResolvedValue({ ok: true, catalogs: [] })
    cinema.real = true
    window.history.replaceState(null, '', '#/cinema')
    render(<App />)
    await screen.findByText('Cinema ainda vazio')
    await user.click(screen.getByRole('button', { name: 'Continuar Filme Pela Metade' }))
    expect(await screen.findByRole('dialog', { name: /player mock filme pela metade/i })).toBeInTheDocument()
    expect(fetchVodSources).toHaveBeenCalledWith('vod_a', expect.any(AbortSignal))
    const { history } = JSON.parse(localStorage.getItem('iptv_library_v2') ?? '{}') as { history: Channel[] }
    expect(history.map(item => item.url)).toEqual(['http://example.test/novo.mp4'])
  })

  it('título de addon começado em outro aparelho pede os streams; sem nenhum, abre a ficha', async () => {
    const user = userEvent.setup()
    const saved = { ...channel('addon:movie:tt1234567', 'Lua'), url: '', catalog: { kind: 'movie' } } as Channel
    localStorage.setItem('iptv_library_v2', JSON.stringify({
      updatedAt: 1, favorites: [], history: [],
      vodProgress: { [saved.id]: { channel: saved, position: 900, duration: 6000, updatedAt: 1 } },
    }))
    const stream = { addon: 'a', addon_name: 'A', kind: 'url', name: 'HD', title: '', url: 'http://example.test/agora.mp4', headers: {}, playable: true, subtitles: [] }
    vi.mocked(fetchAddonStreams).mockResolvedValueOnce({ ok: true, streams: [stream as never], addons: [] })
      .mockResolvedValueOnce({ ok: true, streams: [], addons: [] })
    window.history.replaceState(null, '', '#/resume')
    render(<App />)
    const resume = await screen.findByRole('button', { name: 'Continuar Lua' })
    await user.click(resume)
    expect(await screen.findByRole('dialog', { name: /player mock lua/i })).toBeInTheDocument()
    expect(screen.getByText('Progresso addon:movie:tt1234567')).toBeInTheDocument()
    await user.click(resume)
    await waitFor(() => expect(window.location.hash).toBe('#/cinema'))
    expect(takeAddonTitle()).toMatchObject({ id: 'tt1234567', type: 'movie', name: 'Lua' })
  })

  it('a troca automática de fonte não cancela o filme que a pessoa acabou de pedir', async () => {
    const user = userEvent.setup()
    const film = (id: string, title: string) => ({ ...channel(id, title), catalog: { kind: 'movie' } }) as Channel
    localStorage.setItem('iptv_library_v2', JSON.stringify({
      updatedAt: 1, favorites: [], history: [film('vod_a', 'Filme Um'), film('vod_x', 'Filme Dois')],
      // O ponto do primeiro filme foi salvo por outra fonte dele.
      vodProgress: { vod_c: { channel: film('vod_c', 'Filme Um'), position: 900, duration: 6000, updatedAt: 1 } },
    }))
    vi.mocked(lookupChannelGroups).mockResolvedValue({})
    const source = (id: string, title: string) => ({ id, title, url: `http://example.test/${id}.mp4`, source: id })
    vi.mocked(fetchVodSources).mockResolvedValueOnce({ ok: true, items: [source('vod_b', 'Filme Um'), source('vod_c', 'Filme Um')] })
    window.history.replaceState(null, '', '#/live/__history__')
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Filme Um' }))
    expect(await screen.findByText('Progresso vod_c')).toBeInTheDocument()

    let answer: (value: Awaited<ReturnType<typeof fetchVodSources>>) => void = () => {}
    vi.mocked(fetchVodSources).mockReturnValueOnce(new Promise(resolve => { answer = resolve }))
    await user.click(screen.getByRole('button', { name: 'Filme Dois' }))
    await user.click(screen.getByRole('button', { name: 'Source failed' }))
    expect(screen.getByRole('dialog', { name: /player mock filme um/i })).toBeInTheDocument()
    await act(async () => answer({ ok: true, items: [source('vod_x', 'Filme Dois')] }))
    expect(screen.getByRole('dialog', { name: /player mock filme dois/i })).toBeInTheDocument()
  })

  it('filme da Minha lista que demora a abrir não toma o player de outro canal', async () => {
    const user = userEvent.setup()
    const item = { id: 'vod_a', title: 'Filme da Lista', url: '', genre: 'Drama', logo: '', source: '', language: 'pt', country: 'BR' }
    localStorage.setItem('iptv_library_v2', JSON.stringify({
      updatedAt: 1, favorites: [], history: [channel('canal', 'Canal Vivo')], vodProgress: {},
      workspace: { saved: [{ kind: 'movie', item }] },
    }))
    vi.mocked(lookupChannelGroups).mockResolvedValue({})
    let answer: (value: Awaited<ReturnType<typeof fetchVodMovies>>) => void = () => {}
    vi.mocked(fetchVodMovies).mockReturnValue(new Promise(resolve => { answer = resolve }))
    window.history.replaceState(null, '', '#/live/__list__')
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Filme da Lista' }))
    window.history.replaceState(null, '', '#/live/__history__')
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    await user.click(await screen.findByRole('button', { name: 'Canal Vivo' }))
    await act(async () => answer({
      ok: true, available: true, total: 1, offset: 0, limit: 100, items: [{ ...item, url: 'http://example.test/a.mp4' }],
    }))
    expect(screen.getByRole('dialog', { name: /player mock canal vivo/i })).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: /player mock filme da lista/i })).not.toBeInTheDocument()
  })

  it('backend incompatível numa categoria mostra o estado e as ações', async () => {
    const user = userEvent.setup()
    vi.mocked(fetchBackendState).mockRejectedValue(new Error(
      'Backend incompatível: feche a versão antiga que ocupa a porta 8472 e abra o app novamente',
    ))
    window.history.replaceState(null, '', '#/live/esportes')
    render(<App />)
    expect(await screen.findByText('Backend indisponível')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    await waitFor(() => expect(fetchBackendState).toHaveBeenCalledTimes(2))
    await user.click(screen.getByRole('button', { name: 'Abrir Operações' }))
    expect(window.location.hash).toBe('#/operations')
  })

  it('link de instalação de addon guarda a URL e abre Configurações', async () => {
    const url = 'https://addon.exemplo.invalid/cfg/manifest.json'
    window.history.replaceState(null, '', `#/install-addon/${encodeURIComponent(url)}`)
    render(<App />)
    expect(await screen.findByText('Settings panel')).toBeInTheDocument()
    expect(window.location.hash).toBe('#/operations/settings')
    expect(sessionStorage.getItem('streamworks.pendingAddonUrl')).toBe(url)
    sessionStorage.clear()
  })

  it('QR da TV guarda o código e abre Configurações', async () => {
    window.history.replaceState(null, '', '#/addon-code/KTR4X9')
    render(<App />)
    expect(await screen.findByText('Settings panel')).toBeInTheDocument()
    expect(window.location.hash).toBe('#/operations/settings')
    expect(sessionStorage.getItem('streamworks.pendingAddonCode')).toBe('KTR4X9')
    sessionStorage.clear()
  })

  it('no Electron, o link streamworks://addon do sistema chega pelo bridge', async () => {
    const url = 'https://addon.exemplo.invalid/cfg/manifest.json'
    let notify: () => void = () => undefined
    const takeAddonLink = vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce(url)
    window.electron = {
      ...window.electron,
      takeAddonLink,
      onAddonLink: (cb: () => void) => { notify = cb; return () => undefined },
    } as Window['electron']
    render(<App />)
    await waitFor(() => expect(takeAddonLink).toHaveBeenCalledTimes(1))
    expect(window.location.hash).toBe('#/hub')
    act(() => notify())
    await waitFor(() => expect(window.location.hash).toBe('#/operations/settings'))
    expect(sessionStorage.getItem('streamworks.pendingAddonUrl')).toBe(url)
    sessionStorage.clear()
  })

  it('recarregar numa página de sistema ou numa aba de Operações volta para ela', async () => {
    window.history.replaceState(null, '', '#/operations/debug')
    const { unmount } = render(<App />)
    expect(await screen.findByText('Debug panel')).toBeInTheDocument()
    unmount()

    window.history.replaceState(null, '', '#/playlists')
    const second = render(<App />)
    expect(await screen.findByText('Playlists panel')).toBeInTheDocument()
    second.unmount()

    window.history.replaceState(null, '', '#/operations/kodi')
    render(<App />)
    expect(await screen.findByText('Operations tab kodi')).toBeInTheDocument()
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    window.history.replaceState(null, '', '#/operations/insights')
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    expect(await screen.findByText('Operations tab insights')).toBeInTheDocument()
  })

  it('categoria sem canais oferece busca', async () => {
    const user = userEvent.setup()
    vi.mocked(fetchChannelGroups).mockResolvedValue({ ok: true, total: 0, offset: 0, limit: 60, groups: [] })
    window.history.replaceState(null, '', '#/live/esportes')
    render(<App />)
    expect(await screen.findByText('Nada carregado nesta seção', {}, { timeout: 4000 })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Buscar canais' }))
    expect(screen.getByRole('dialog', { name: /search mock/i })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Close search' }))
    expect(screen.queryByRole('dialog', { name: /search mock/i })).not.toBeInTheDocument()
  })

  describe('favorito de um card avulso', () => {
    // O histórico guarda a fonte tocada; o favorito guarda a chave do grupo.
    const source = channel('fonte-1', 'UFC')
    const resolved: ChannelGroup = {
      ...channelToGroup(source),
      key: 'card-ufc',
      variant_count: 2,
      variants: [channelToGroup(source).primary, { ...channelToGroup(source).primary, id: 'fonte-2' }],
    }

    beforeEach(() => {
      localStorage.setItem('iptv_library_v2', JSON.stringify({
        updatedAt: 1, favorites: [], history: [source], vodProgress: {},
      }))
      vi.mocked(lookupChannelGroups).mockImplementation(async keys => Object.fromEntries(
        keys.filter(key => key === 'fonte-1' || key === 'card-ufc').map(key => [key, resolved]),
      ))
    })

    it('o coração segue marcado depois que o backend troca a fonte pela chave do grupo', async () => {
      const user = userEvent.setup()
      render(<App />)
      const heart = await screen.findByRole('button', { name: 'Favoritar UFC' })
      expect(heart).toHaveAttribute('aria-pressed', 'false')

      await user.click(heart)
      await waitFor(() => expect(lookupChannelGroups).toHaveBeenCalledWith(['card-ufc']))
      expect(screen.getByText('Hub favoritos 1')).toBeInTheDocument()
      expect(heart).toHaveAttribute('aria-pressed', 'true')
      const stored = JSON.parse(localStorage.getItem('iptv_library_v2') ?? '{}')
      expect(stored.favorites.map((entry: { key: string }) => entry.key)).toEqual(['card-ufc'])

      // O segundo toque tira o favorito do grupo, em vez de criar outro.
      await user.click(heart)
      await waitFor(() => expect(screen.getByText('Hub favoritos 0')).toBeInTheDocument())
      expect(heart).toHaveAttribute('aria-pressed', 'false')
    })

    it('no início o zapping e os vizinhos juntam favoritos e recentes sem repetir o canal', async () => {
      const user = userEvent.setup()
      localStorage.setItem('iptv_library_v2', JSON.stringify({
        updatedAt: 1,
        favorites: [{ key: 'card-ufc', channel: source, addedAt: 1 }],
        history: [source, channel('outro', 'Outro Canal')],
        vodProgress: {},
      }))
      render(<App />)
      await user.click(await screen.findByRole('button', { name: 'Tocar UFC' }))
      expect(await screen.findByText('Vizinhos UFC, Outro Canal')).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'Zap next' }))
      expect(screen.getByRole('dialog', { name: /player mock outro canal/i })).toBeInTheDocument()
    })
  })

  describe('fora do Electron (navegador e PWA)', () => {
    beforeEach(() => {
      window.electron = undefined
    })

    it('Operações vira só o painel de estatísticas', async () => {
      const user = userEvent.setup()
      render(<App />)
      const sidebar = await screen.findByRole('complementary', { name: /sidebar mock/i })
      await user.click(within(sidebar).getByRole('button', { name: 'Stats' }))
      expect(await screen.findByText('Stats panel')).toBeInTheDocument()
      expect(screen.queryByText(/Operations panel/)).not.toBeInTheDocument()
      expect(window.location.hash).toBe('#/operations/stats')
    })

    it('backend fora do ar não oferece Operações', async () => {
      vi.mocked(fetchBackendState).mockRejectedValue(new Error('Backend incompatível: versão antiga'))
      window.history.replaceState(null, '', '#/live/destaque')
      render(<App />)
      expect(await screen.findByText('Backend indisponível')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Tentar novamente' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Abrir Operações' })).not.toBeInTheDocument()
    })
  })

  it('Ao vivo abre a página do guia, leva às categorias e alimenta o zapping', async () => {
    const user = userEvent.setup()
    window.history.replaceState(null, '', '#/live')
    render(<App />)
    expect(await screen.findByText('Live panel destaque,esportes,todos')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Live play' }))
    expect(screen.getByRole('dialog', { name: /player mock guia a/i })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Zap next' }))
    expect(screen.getByRole('dialog', { name: /player mock guia b/i })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Close player' }))

    await user.click(screen.getByRole('button', { name: 'Live esportes' }))
    expect(window.location.hash).toBe('#/live/esportes')
  })

  it('série escolhida na busca abre o Cinema com ela guardada', async () => {
    const user = userEvent.setup()
    render(<App />)
    await waitFor(() => expect(screen.getByRole('main', { name: /biblioteca iptv/i })).toBeInTheDocument())
    await user.keyboard('/')
    await user.click(screen.getByRole('button', { name: 'Open series' }))

    expect(await screen.findByText('Cinema panel')).toBeInTheDocument()
    expect(window.location.hash).toBe('#/cinema')
    expect(takeSeries()).toEqual(expect.objectContaining({ id: 's1' }))
  })

  it('título de addon escolhido na busca abre o Cinema com ele guardado', async () => {
    const user = userEvent.setup()
    render(<App />)
    await waitFor(() => expect(screen.getByRole('main', { name: /biblioteca iptv/i })).toBeInTheDocument())
    await user.keyboard('/')
    await user.click(screen.getByRole('button', { name: 'Open addon title' }))

    expect(await screen.findByText('Cinema panel')).toBeInTheDocument()
    expect(window.location.hash).toBe('#/cinema')
    expect(takeAddonTitle()).toEqual(expect.objectContaining({ id: 'tt1', name: 'Filme do Addon' }))
    // Lido uma vez: a ficha não reabre sozinha na próxima visita ao Cinema.
    expect(takeAddonTitle()).toBeNull()
  })

  it('no celular o menu fechado fica inerte e abre pela barra de abas', async () => {
    const user = userEvent.setup()
    const matchMedia = window.matchMedia
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: (query: string) => ({
        matches: query === '(max-width: 767px)', media: query, addEventListener: () => {}, removeEventListener: () => {},
      }),
    })
    try {
      render(<App />)
      const sidebar = await screen.findByLabelText(/sidebar mock/i)
      const drawer = sidebar.parentElement as HTMLElement
      expect(drawer).toHaveAttribute('inert')
      await user.click(screen.getByRole('button', { name: 'Menu' }))
      expect(drawer).not.toHaveAttribute('inert')
    } finally {
      Object.defineProperty(window, 'matchMedia', { configurable: true, value: matchMedia })
    }
  })
})
