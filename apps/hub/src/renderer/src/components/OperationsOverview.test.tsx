import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { OperationsOverviewResponse } from '@/types'
import OperationsOverview from './OperationsOverview'
import { fetchOperationsOverview } from '@/api/client'

vi.mock('@/api/client', () => ({ fetchOperationsOverview: vi.fn() }))

const NOW = Date.parse('2026-09-22T18:00:00Z')

const overview: OperationsOverviewResponse = {
  ok: true,
  generated_at: '2026-09-22T17:59:50Z',
  network: {
    observed: true,
    observed_at: '2026-09-22T17:00:00Z',
    run_kind: 'daily',
    vpn_on: true,
    vpn_label: 'Mullvad ON (conectado)',
    egress: { ip: '169.150.198.72', city: 'Sao Paulo', country: 'Brazil', organization: 'DataPacket' },
    dns: { unbound: true, resolvers: ['127.0.0.11'] },
    tor_socks: true,
    http_proxy: false,
  },
  schedule: {
    available: true,
    timezone: 'America/Sao_Paulo',
    jobs: [
      {
        id: 'daily',
        label: 'Pipeline daily',
        description: 'Busca e valida.',
        scheduled: true,
        cron: '0 2,14 * * *',
        when: 'todo dia, 02:00, 14:00',
        next_run: '2026-09-22T20:00:00Z',
        last_run: { status: 'failed', finished_at: '2026-09-22T15:00:00Z' },
      },
      {
        id: 'watchdog',
        label: 'Watchdog',
        description: 'Avisa atrasos.',
        scheduled: true,
        when: 'todo dia, 09:00, 21:00',
        next_run: '2026-09-23T00:00:00Z',
        last_activity: '2026-09-22T12:00:00Z',
      },
      { id: 'vod', label: 'Pipeline VOD', description: 'Filmes.', scheduled: false },
    ],
  },
  integrations: [
    { id: 'tmdb', label: 'TMDB', description: 'Capas.', configured: true, missing: [] },
    { id: 'telegram', label: 'Bot do Telegram', description: 'Alertas.', configured: false, missing: ['TELEGRAM_CHAT_ID'] },
  ],
  runs: {
    daily: { status: 'completed', preset: 'sweet-daily', duration: 7500, finished_at: '2026-09-22T15:00:00Z', requested_by: 'cron' },
    'vod-enrich': { status: 'running', started_at: '2026-09-22T17:00:00Z', duration: '1h' },
    custom: {},
  },
  queue: { kind: 'full', status: 'pending' },
}

describe('OperationsOverview', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    vi.mocked(fetchOperationsOverview).mockReset()
  })

  afterEach(() => vi.useRealTimers())

  it('mostra rede, runs, agendamentos e integrações', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue(overview)
    render(<OperationsOverview backendReady />)

    const network = await screen.findByRole('region', { name: 'Rede e VPN' })
    expect(within(network).getByText('VPN ligada')).toBeInTheDocument()
    expect(within(network).getByText('169.150.198.72')).toBeInTheDocument()
    expect(within(network).getByText('Sao Paulo, Brazil')).toBeInTheDocument()
    expect(within(network).getByText('Unbound · 127.0.0.11')).toBeInTheDocument()
    expect(within(network).getByText('Tor SOCKS')).toBeInTheDocument()
    expect(within(network).getByText(/run daily há 1h/)).toBeInTheDocument()

    const runs = screen.getByRole('region', { name: 'Últimos runs' })
    expect(within(runs).getByText('fila: full pending')).toBeInTheDocument()
    expect(within(runs).getByText('sweet-daily · 2h 05min · há 3h · por cron')).toBeInTheDocument()
    expect(within(runs).getByText('Capas e fichas (TMDB)')).toBeInTheDocument()
    expect(within(runs).getByText('1h · há 1h')).toBeInTheDocument()
    expect(within(runs).getByText('custom')).toBeInTheDocument()

    const schedule = screen.getByRole('region', { name: 'Agendamentos' })
    expect(within(schedule).getByText('America/Sao_Paulo · 2 de 3 agendados')).toBeInTheDocument()
    expect(within(schedule).getByText('failed')).toBeInTheDocument()
    expect(within(schedule).getByText('em 2h')).toBeInTheDocument()
    expect(within(schedule).getByText('agendado')).toBeInTheDocument()
    expect(within(schedule).getByText('não agendado')).toBeInTheDocument()

    const integrations = screen.getByRole('region', { name: 'Integrações' })
    expect(within(integrations).getByText('1 de 2 configuradas')).toBeInTheDocument()
    expect(within(integrations).getByText('TELEGRAM_CHAT_ID no .env')).toBeInTheDocument()
  })

  it('mostra versões alinhadas sem avisos', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      versions: {
        status: 'ok',
        code_revision: 'abcdef1234567890',
        compute: { main: 'abcdef1234567890', checkout: 'abcdef1234567890', branch: 'main', dirty: false, image_revision: 'abcdef1234567890' },
        index: { run_id: 'run-aaaa1111', built_at: '2026-09-22T16:00:00Z', cards: 12345, urls: 40000, matches_published: true },
        published_run_id: 'run-aaaa1111',
        derivatives: {
          run_id: 'run-aaaa1111',
          status: 'ok',
          failed_steps: [],
          steps: {
            'channel-index': { status: 'ok', seconds: 40 },
            funnel: { status: 'ok', seconds: 3 },
            'classification-audit': { status: 'ok', seconds: 5 },
          },
        },
        metadata: { available: true, movies: 26061, series: 10962, omdb_pending: 0, updated_at: '2026-09-22T17:00:00Z' },
        warnings: [],
      },
    })
    render(<OperationsOverview backendReady />)

    const versions = await screen.findByRole('region', { name: 'Versões' })
    expect(within(versions).getByText('alinhado')).toBeInTheDocument()
    expect(within(versions).getAllByText('abcdef123456')).toHaveLength(3)
    expect(within(versions).getByText('Main publicado')).toBeInTheDocument()
    expect(within(versions).getByText('abcdef123456 · main')).toBeInTheDocument()
    expect(within(versions).getByText(/12\.345 cards · há 2h/)).toBeInTheDocument()
    expect(within(versions).getByText(/26\.061 filmes · 10\.962 séries · há 1h/)).toBeInTheDocument()
    const steps = within(versions).getByRole('list', { name: 'Passos dos derivados' })
    expect(within(steps).getByText('Índice de canais')).toBeInTheDocument()
    // AUD-45: o funil do run e a auditoria aparecem com rótulo, não com o nome cru.
    expect(within(steps).getByText('Funil do run')).toBeInTheDocument()
    expect(within(steps).queryByText('funnel')).not.toBeInTheDocument()
    expect(within(steps).getByText('Auditoria da classificação')).toBeInTheDocument()
    expect(within(versions).queryByRole('alert')).not.toBeInTheDocument()
  })

  it('avisa quando host, cálculo, índice e derivados divergem', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      versions: {
        status: 'warn',
        code_revision: null,
        compute: { checkout: '1111111aaaaaaa', branch: 'feat/x', dirty: true, image_revision: null },
        index: null,
        published_run_id: 'run-bbbb2222',
        derivatives: {
          run_id: 'run-bbbb2222',
          status: 'failed',
          failed_steps: ['channel-index'],
          steps: { 'channel-index': { status: 'failed', detail: 'rc=1' }, custom: { status: 'ok' } },
        },
        metadata: { available: false },
        warnings: ['Índice de canais ausente.', 'Derivados do run run-bbbb falharam: channel-index.'],
      },
    })
    render(<OperationsOverview backendReady />)

    const versions = await screen.findByRole('region', { name: 'Versões' })
    expect(within(versions).getByText('2 divergências')).toBeInTheDocument()
    expect(within(versions).getByText('ausente')).toBeInTheDocument()
    expect(within(versions).getByText('falharam')).toBeInTheDocument()
    expect(within(versions).getByText('ausentes')).toBeInTheDocument()
    expect(within(versions).getByText('1111111aaaaa · feat/x · alterado')).toBeInTheDocument()
    expect(within(versions).getByText('rc=1')).toBeInTheDocument()
    expect(within(versions).getByText('custom')).toBeInTheDocument()
    const alert = within(versions).getByRole('alert')
    expect(alert).toHaveTextContent('Índice de canais ausente.')
    expect(alert).toHaveTextContent('falharam: channel-index')
  })

  it('mostra uma divergência no singular e esconde o card sem versões', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      versions: {
        status: 'warn',
        code_revision: 'abc1234',
        compute: null,
        index: { run_id: null, built_at: null, cards: null, urls: null, matches_published: false },
        published_run_id: null,
        derivatives: null,
        warnings: ['Revisão desconhecida.'],
      },
    })
    const { unmount } = render(<OperationsOverview backendReady />)
    const versions = await screen.findByRole('region', { name: 'Versões' })
    expect(within(versions).getByText('1 divergência')).toBeInTheDocument()
    expect(within(versions).getAllByText('—').length).toBeGreaterThanOrEqual(3)
    unmount()

    vi.mocked(fetchOperationsOverview).mockResolvedValue(overview)
    render(<OperationsOverview backendReady />)
    await screen.findByRole('region', { name: 'Rede e VPN' })
    expect(screen.queryByRole('region', { name: 'Versões' })).not.toBeInTheDocument()
  })

  it('mostra a auditoria de classificação com achados, sem achados e sem relatório', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      classification: {
        available: true,
        run_id: 'run-1',
        generated_at: '2026-09-22T16:00:00Z',
        cards: 23456,
        total: 3,
        totals: { index_family_outside_genre: 1, keyword_cross_category: 2 },
        keywords: [{ keyword: 'cultura', profile: 'news-and-docs', cards: 12 }],
        families: [{ key: 'SPORTV3', family: 'sportv', genre: 'outros', expected: 'esportes' }],
      },
    })
    const { unmount } = render(<OperationsOverview backendReady />)
    const card = await screen.findByRole('region', { name: 'Classificação' })
    expect(within(card).getByText('3 achados')).toBeInTheDocument()
    expect(within(card).getByText('Palavra-chave em outra categoria')).toBeInTheDocument()
    expect(within(card).getByText('cultura')).toBeInTheDocument()
    expect(within(card).getByText(/em news-and-docs · 12 cards/)).toBeInTheDocument()
    expect(within(card).getByText(/em outros, esperado esportes/)).toBeInTheDocument()
    expect(within(card).getByText(/23\.456 cards auditados · há 2h/)).toBeInTheDocument()
    unmount()

    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      classification: { available: true, total: 1, totals: { keyword_cross_category: 1 } },
    })
    const second = render(<OperationsOverview backendReady />)
    const single = await screen.findByRole('region', { name: 'Classificação' })
    expect(within(single).getByText('1 achado')).toBeInTheDocument()
    second.unmount()

    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      classification: { available: true, total: 0, totals: {}, cards: null, generated_at: null },
    })
    const third = render(<OperationsOverview backendReady />)
    expect(await screen.findByText('sem achados')).toBeInTheDocument()
    third.unmount()

    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      classification: { available: false },
    })
    render(<OperationsOverview backendReady />)
    expect(await screen.findByText('sem relatório')).toBeInTheDocument()
  })

  it('mostra a latência das rotas e alerta a rota lenta', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      latency: {
        window: 512,
        min_samples: 20,
        routes: [
          { route: '/api/logo-proxy', count: 40, p50_ms: 800, p95_ms: 150000, max_ms: 151000, limit_ms: 2000 },
          { route: '/api/state', count: 90, p50_ms: 3.2, p95_ms: 12.6, max_ms: 20, limit_ms: null },
        ],
        alerts: [{ route: '/api/logo-proxy', p95_ms: 150000, limit_ms: 2000, count: 40 }],
      },
    })
    const { unmount } = render(<OperationsOverview backendReady />)
    const card = await screen.findByRole('region', { name: 'Latência das rotas' })
    expect(within(card).getByText('1 rota lenta')).toBeInTheDocument()
    expect(within(card).getByRole('alert')).toHaveTextContent('/api/logo-proxy: p95 150 s, limite 2 s (40 pedidos)')
    expect(within(card).getByText('150 s / 2 s')).toBeInTheDocument()
    expect(within(card).getByText('13 ms')).toBeInTheDocument()
    expect(within(card).getByText(/Últimos 512 pedidos/)).toBeInTheDocument()
    unmount()

    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      latency: {
        window: 512,
        min_samples: 20,
        routes: [
          { route: '/api/a', count: 30, p50_ms: 1, p95_ms: 3000, max_ms: 3000, limit_ms: 1000 },
          { route: '/api/b', count: 30, p50_ms: 1, p95_ms: 3000, max_ms: 3000, limit_ms: 1000 },
        ],
        alerts: [
          { route: '/api/a', p95_ms: 3000, limit_ms: 1000, count: 30 },
          { route: '/api/b', p95_ms: 3000, limit_ms: 1000, count: 30 },
        ],
      },
    })
    const second = render(<OperationsOverview backendReady />)
    expect(await screen.findByText('2 rotas lentas')).toBeInTheDocument()
    second.unmount()

    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      latency: { window: 512, min_samples: 20, routes: [{ route: '/api/state', count: 1, p50_ms: 1, p95_ms: 1, max_ms: 1, limit_ms: null }], alerts: [] },
    })
    const third = render(<OperationsOverview backendReady />)
    expect(await screen.findByText('dentro do limite')).toBeInTheDocument()
    third.unmount()

    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      latency: { window: 512, min_samples: 20, routes: [], alerts: [] },
    })
    render(<OperationsOverview backendReady />)
    expect(await screen.findByText(/Nenhum pedido \/api\//)).toBeInTheDocument()
    expect(screen.getByText('sem dados')).toBeInTheDocument()
  })

  it('trata backend parado, falha, recarga e ausência de dados', async () => {
    vi.useRealTimers()
    const user = userEvent.setup()
    const { rerender } = render(<OperationsOverview backendReady={false} />)
    expect(screen.getByText('Aguardando o backend…')).toBeInTheDocument()

    vi.mocked(fetchOperationsOverview).mockRejectedValueOnce(new Error('offline'))
    rerender(<OperationsOverview backendReady />)
    expect(await screen.findByRole('alert')).toHaveTextContent('offline')

    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      network: { observed: false },
      schedule: { available: false, timezone: null, jobs: [] },
      runs: {},
      queue: null,
    })
    await user.click(screen.getByRole('button', { name: 'tentar de novo' }))
    expect(await screen.findByText('sem dados')).toBeInTheDocument()
    expect(screen.getByText('cron não encontrado')).toBeInTheDocument()
    expect(screen.getByText('fila vazia')).toBeInTheDocument()
    expect(screen.getByText(/Nenhum run registrado/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Atualizar' }))
    expect(fetchOperationsOverview).toHaveBeenCalledTimes(3)
  })
})

describe('OperationsOverview - COV-07: bordas', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    vi.mocked(fetchOperationsOverview).mockReset()
  })

  afterEach(() => vi.useRealTimers())

  it('rede sem VPN, sem DNS próprio e sem proxy; dados ausentes viram travessão', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      network: {
        ...overview.network,
        vpn_on: false,
        vpn_label: 'Mullvad OFF',
        egress: {},
        dns: { unbound: false, resolvers: [] },
        tor_socks: false,
        http_proxy: true,
      },
    } as never)
    render(<OperationsOverview backendReady />)
    const network = await screen.findByRole('region', { name: 'Rede e VPN' })
    expect(within(network).getByText('VPN desligada')).toBeInTheDocument()
    expect(within(network).getByText('sistema · —')).toBeInTheDocument()
    expect(within(network).getByText('HTTP')).toBeInTheDocument()
    expect(within(network).getAllByText('—').length).toBeGreaterThanOrEqual(3)
  })

  it('rede nunca observada mostra "sem dados"', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({ ...overview, network: { observed: false } } as never)
    render(<OperationsOverview backendReady />)
    const network = await screen.findByRole('region', { name: 'Rede e VPN' })
    expect(within(network).getByText('sem dados')).toBeInTheDocument()
  })

  it('versões com cálculo ausente, índice ausente e fichas ausentes', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      versions: {
        status: 'warn',
        code_revision: 'abcdef1234567890',
        compute: null,
        index: null,
        published_run_id: null,
        derivatives: null,
        metadata: { available: false },
        warnings: ['Fichas do Cinema ausentes no host.'],
      },
    } as never)
    render(<OperationsOverview backendReady />)
    const versions = await screen.findByRole('region', { name: 'Versões' })
    expect(within(versions).getByText('ausente')).toBeInTheDocument()
    expect(within(versions).getByText('ausentes')).toBeInTheDocument()
    expect(within(versions).queryByText('Main publicado')).not.toBeInTheDocument()
    expect(within(versions).getAllByText('—').length).toBeGreaterThanOrEqual(1)
  })

  it('cálculo alterado sem branch, índice sem contagem e fichas sem data', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      versions: {
        status: 'ok',
        code_revision: 'abcdef1234567890',
        compute: { checkout: 'abcdef1234567890', dirty: true, image_revision: 'abcdef1234567890' },
        index: { run_id: 'run-bbbb2222', matches_published: true },
        published_run_id: 'run-bbbb2222',
        derivatives: null,
        metadata: { available: true },
        warnings: [],
      },
    } as never)
    render(<OperationsOverview backendReady />)
    const versions = await screen.findByRole('region', { name: 'Versões' })
    expect(within(versions).getByText('abcdef123456 · alterado')).toBeInTheDocument()
    expect(within(versions).getByText('0 filmes · 0 séries')).toBeInTheDocument()
    expect(within(versions).getAllByText('run-bbbb').length).toBeGreaterThanOrEqual(1)
  })

  it('auditoria sem total nem contagens mostra "sem achados"', async () => {
    vi.mocked(fetchOperationsOverview).mockResolvedValue({
      ...overview,
      classification: { available: true },
    } as never)
    render(<OperationsOverview backendReady />)
    const card = await screen.findByRole('region', { name: 'Classificação' })
    expect(within(card).getByText('sem achados')).toBeInTheDocument()
  })

  it('falha com valor cru aparece como texto', async () => {
    vi.mocked(fetchOperationsOverview).mockRejectedValue('backend reiniciando')
    render(<OperationsOverview backendReady />)
    expect(await screen.findByText(/backend reiniciando/)).toBeInTheDocument()
  })
})
