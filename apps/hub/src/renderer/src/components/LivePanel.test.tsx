import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchGuideNow } from '@/api/client'
import type { GuideNowResponse, GuideNowSection } from '@/api/client'
import { channelToGroup } from '@/lib/groups'
import type { Category, Channel, ChannelGroup } from '@/types'
import LivePanel, { LIVE_REFRESH_MS, LIVE_RETRY_MS, LIVE_SECTION_PREVIEW, airing, lastEnded } from './LivePanel'

vi.mock('@/api/client', () => ({
  fetchGuideNow: vi.fn(),
  apiBase: () => '',
}))

// 13/12/2026 15:00:00 no fuso do teste.
const NOW = new Date(2026, 11, 13, 15, 0, 0).getTime() / 1000
const at = (minutes: number) => NOW + minutes * 60

function group(id: string, title: string, extra: Partial<ChannelGroup> = {}): ChannelGroup {
  const channel: Channel = { id, title, url: `http://x/${id}`, logo: '', group: 'G', source: 's', quality: 'HD', tvg_id: id }
  return { ...channelToGroup(channel), ...extra }
}

const programme = (title: string, start: number, stop: number) => ({ title, start, stop })

function sportsSection(): GuideNowSection {
  const multi = group('espn-a', 'ESPN 🇧🇷')
  return {
    slug: 'esportes',
    title: 'Esportes',
    total: 9,
    live: [
      {
        group: { ...multi, key: 'ESPN', variant_count: 2, variants: [multi.primary, { ...multi.primary, id: 'espn-b' }] },
        now: programme('Flamengo x Vasco', at(-30), at(90)),
        next: programme('Pós-jogo', at(90), at(120)),
      },
      { group: group('band', 'BandSports'), now: programme('Hipismo', at(-10), at(50)) },
    ],
    upcoming: [
      { group: group('combate', 'Combate'), next: programme('Luta Principal', at(45), at(165)) },
      { group: group('sportv', 'SporTV'), next: programme('Troca de Passes', at(120), at(180)) },
      // Já começou: sai da lista de "a seguir".
      { group: group('velho', 'Velho'), next: programme('Passou', at(-5), at(20)) },
    ],
  }
}

function newsSection(count: number): GuideNowSection {
  return {
    slug: 'noticias',
    title: 'Notícias',
    total: count,
    live: Array.from({ length: count }, (_, index) => ({
      group: group(`news-${index}`, `Jornal ${index}`),
      now: programme(`Edição ${index}`, at(-20), at(40)),
    })),
    upcoming: [],
  }
}

const response = (sections: GuideNowSection[], ready = true): GuideNowResponse => ({ ok: true, ready, now: NOW, sections })

const categories: Category[] = [
  { slug: 'destaque', title: 'Em Destaque', count: 24 },
  { slug: 'esportes', title: 'Esportes', count: 170 },
  { slug: '__favorites__', title: 'Favoritos', count: 1 },
]

function renderLive(props: Partial<React.ComponentProps<typeof LivePanel>> = {}) {
  const onNavigate = vi.fn()
  const onPlay = vi.fn()
  const onGroupsChange = vi.fn()
  const utils = render(
    <LivePanel backendReady categories={categories} onNavigate={onNavigate} onPlay={onPlay} onGroupsChange={onGroupsChange} {...props} />,
  )
  return { ...utils, onNavigate, onPlay, onGroupsChange }
}

describe('LivePanel', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(NOW * 1000)
    vi.mocked(fetchGuideNow).mockResolvedValue(response([sportsSection(), newsSection(2)]))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('o guia seleciona o canal e permite ir para a categoria', async () => {
    const { onPlay, onNavigate } = renderLive({ guide: true })
    fireEvent.click(await screen.findByText('Jornal 0'))
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({card_name:'Jornal 0'}), 'inline', undefined)
    fireEvent.click(screen.getByText(/Notícias ›/))
    expect(onNavigate).toHaveBeenCalledWith('noticias')
  })

  it('abre com esportes no ar, com horário, progresso e o que vem a seguir', async () => {
    const { onPlay, onGroupsChange } = renderLive()
    expect(document.querySelector('[data-live-skeleton]')).toBeInTheDocument()

    const sports = await screen.findByRole('region', { name: /Esportes/ })
    const live = within(sports).getByRole('list', { name: 'Esportes no ar' })
    const first = within(live).getByRole('button', { name: 'Assistir ESPN: Flamengo x Vasco' })
    // Bandeira emoji do nome da fonte não aparece.
    expect(first).toHaveTextContent('ESPN')
    expect(first).not.toHaveTextContent('🇧🇷')
    expect(first).toHaveTextContent('14:30–16:30')
    expect(within(first).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '25')
    expect(first).toHaveTextContent('16:30 Pós-jogo')
    expect(within(sports).getByTitle('9 canais com programa no ar')).toHaveTextContent('9')

    fireEvent.click(first)
    expect(onPlay).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'espn-a', card_name: 'ESPN 🇧🇷' }),
      'inline',
      [expect.objectContaining({ id: 'espn-a' }), expect.objectContaining({ id: 'espn-b' })],
    )
    fireEvent.click(within(live).getByRole('button', { name: 'Assistir BandSports: Hipismo' }))
    expect(onPlay).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'band' }), 'inline', undefined)

    // O zapping do player segue a ordem da página, sem repetir canal. A lista
    // sai num efeito depois da resposta do guia. Sob carga a tela já mostrava
    // os programas e o efeito seguia na fila do React, com a lista vazia do
    // carregamento como última chamada (reprovou o CI); o `act` esvazia a fila.
    await act(async () => {})
    expect(onGroupsChange.mock.lastCall?.[0].map((item: ChannelGroup) => item.key)).toEqual([
      'ESPN', 'band', 'combate', 'sportv', 'velho', 'news-0', 'news-1',
    ])
  })

  it('programa que acabou dá lugar ao seguinte e pede a lista nova uma vez', async () => {
    const item = sportsSection().live[0]
    // No ar: nada muda.
    expect(airing(item, NOW).now?.title).toBe('Flamengo x Vasco')
    expect(airing(item, NOW).next?.title).toBe('Pós-jogo')
    // Acabou e o seguinte já começou: o cartão mostra o seguinte, sem "a seguir".
    expect(airing(item, at(95))).toEqual({ now: item.next })
    // Acabou sem seguinte conhecido, ou o seguinte também acabou: fica como veio.
    expect(airing({ ...item, next: undefined }, at(95)).now?.title).toBe('Flamengo x Vasco')
    expect(airing(item, at(200)).now?.title).toBe('Flamengo x Vasco')
    expect(lastEnded([sportsSection()], NOW)).toBe(0)
    expect(lastEnded([sportsSection()], at(95))).toBe(at(90))

    renderLive()
    await screen.findByRole('button', { name: 'Assistir ESPN: Flamengo x Vasco' })
    expect(fetchGuideNow).toHaveBeenCalledTimes(1)
    // 55 min depois o Hipismo (BandSports) acabou; o servidor segue devolvendo o mesmo.
    vi.setSystemTime(at(55) * 1000)
    await act(async () => { vi.advanceTimersByTime(30_000) })
    expect(fetchGuideNow).toHaveBeenCalledTimes(2)
    // Guia atrasado: não insiste a cada tique.
    await act(async () => { vi.advanceTimersByTime(30_000) })
    await act(async () => { vi.advanceTimersByTime(30_000) })
    expect(fetchGuideNow).toHaveBeenCalledTimes(2)
  })

  it('lista os próximos programas de esporte em ordem, com quanto falta', async () => {
    const { onPlay } = renderLive()
    const upcoming = await screen.findByRole('list', { name: 'Próximos programas de esporte' })
    const rows = within(upcoming).getAllByRole('button')
    expect(rows.map(row => row.getAttribute('aria-label'))).toEqual([
      'Abrir Combate: Luta Principal às 15:45',
      'Abrir SporTV: Troca de Passes às 17:00',
    ])
    expect(rows[0]).toHaveTextContent('em 45 min')
    expect(rows[1]).toHaveTextContent('em 2h')
    fireEvent.click(rows[0])
    expect(onPlay).toHaveBeenCalledWith(expect.objectContaining({ id: 'combate' }), 'inline', undefined)
  })

  it('o relógio anda: progresso e contagem mudam sem novo pedido', async () => {
    renderLive()
    const first = await screen.findByRole('button', { name: 'Assistir ESPN: Flamengo x Vasco' })
    vi.setSystemTime((NOW + 30 * 60) * 1000)
    act(() => { vi.advanceTimersByTime(30_000) })
    expect(within(first).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50')
    expect(screen.getByRole('button', { name: /Luta Principal/ })).toHaveTextContent('em 15 min')
    expect(fetchGuideNow).toHaveBeenCalledTimes(1)
  })

  it('as outras categorias mostram uma prévia, abrem o resto e levam à grade', async () => {
    vi.mocked(fetchGuideNow).mockResolvedValue(response([newsSection(LIVE_SECTION_PREVIEW + 2)]))
    const { onNavigate } = renderLive()
    const news = await screen.findByRole('region', { name: /Notícias/ })
    const cards = () => within(news).getAllByRole('button', { name: /^Assistir Jornal/ })
    expect(cards()).toHaveLength(LIVE_SECTION_PREVIEW)
    // Sem esportes no guia, a seção de esportes não aparece.
    expect(screen.queryByRole('region', { name: /Esportes/ })).not.toBeInTheDocument()

    const more = within(news).getByRole('button', { name: 'Mostrar mais (2)' })
    fireEvent.click(more)
    expect(cards()).toHaveLength(LIVE_SECTION_PREVIEW + 2)
    fireEvent.click(within(news).getByRole('button', { name: 'Mostrar menos' }))
    expect(cards()).toHaveLength(LIVE_SECTION_PREVIEW)

    fireEvent.click(within(news).getByRole('button', { name: 'Ver canais de Notícias' }))
    expect(onNavigate).toHaveBeenCalledWith('noticias')
  })

  it('os atalhos do topo levam à grade de cada categoria real', async () => {
    const { onNavigate } = renderLive()
    const shortcuts = screen.getByRole('navigation', { name: 'Canais por categoria' })
    expect(within(shortcuts).getAllByRole('button').map(button => button.textContent)).toEqual(['Em Destaque', 'Esportes'])
    fireEvent.click(within(shortcuts).getByRole('button', { name: 'Em Destaque' }))
    expect(onNavigate).toHaveBeenCalledWith('destaque')
    await screen.findByRole('region', { name: /Esportes/ })
  })

  it('guia ainda sendo montado avisa e pergunta de novo em um minuto', async () => {
    vi.mocked(fetchGuideNow).mockResolvedValue(response([], false))
    const { onNavigate } = renderLive()
    expect(await screen.findByRole('heading', { name: 'O guia está sendo montado' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ver canais' }))
    expect(onNavigate).toHaveBeenCalledWith('destaque')

    vi.mocked(fetchGuideNow).mockResolvedValue(response([sportsSection()]))
    await act(async () => { vi.advanceTimersByTime(LIVE_RETRY_MS) })
    expect(await screen.findByRole('region', { name: /Esportes/ })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'O guia está sendo montado' })).not.toBeInTheDocument()
  })

  it('guia pronto e vazio diz que não há programação', async () => {
    vi.mocked(fetchGuideNow).mockResolvedValue(response([]))
    renderLive()
    expect(await screen.findByRole('heading', { name: 'Sem programação no guia agora' })).toBeInTheDocument()
  })

  it('falha ao ler o guia oferece tentar de novo e a grade', async () => {
    vi.mocked(fetchGuideNow).mockRejectedValueOnce(new Error('404'))
    const { onNavigate } = renderLive()
    expect(await screen.findByRole('heading', { name: 'Programação indisponível' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ver canais' }))
    expect(onNavigate).toHaveBeenCalledWith('destaque')

    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByRole('region', { name: /Esportes/ })).toBeInTheDocument()
  })

  it('atualiza a cada cinco minutos e ao voltar para a aba; erro depois não apaga a tela', async () => {
    renderLive()
    await screen.findByRole('region', { name: /Esportes/ })
    expect(fetchGuideNow).toHaveBeenCalledTimes(1)

    vi.mocked(fetchGuideNow).mockRejectedValueOnce(new Error('rede'))
    await act(async () => { vi.advanceTimersByTime(LIVE_REFRESH_MS) })
    expect(fetchGuideNow).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('region', { name: /Esportes/ })).toBeInTheDocument()

    await act(async () => { document.dispatchEvent(new Event('visibilitychange')) })
    expect(fetchGuideNow).toHaveBeenCalledTimes(3)
  })

  it('sem backend não pede nada; ao desmontar para de atualizar', async () => {
    const { rerender, unmount } = renderLive({ backendReady: false })
    await act(async () => {})
    expect(fetchGuideNow).not.toHaveBeenCalled()

    rerender(<LivePanel backendReady categories={[]} onNavigate={() => {}} onPlay={() => {}} />)
    await waitFor(() => expect(fetchGuideNow).toHaveBeenCalledTimes(1))
    expect(screen.queryByRole('navigation', { name: 'Canais por categoria' })).not.toBeInTheDocument()
    unmount()
    await act(async () => { vi.advanceTimersByTime(LIVE_REFRESH_MS * 2) })
    expect(fetchGuideNow).toHaveBeenCalledTimes(1)
  })
})
