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
