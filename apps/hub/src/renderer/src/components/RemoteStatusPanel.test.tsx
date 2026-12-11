import { act, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchRemoteStatus } from '@/api/client'
import RemoteStatusPanel from './RemoteStatusPanel'

vi.mock('@/api/client', () => ({
  fetchRemoteStatus: vi.fn(),
}))

describe('RemoteStatusPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('mostra progresso da full-validation e métricas do droplet', async () => {
    vi.mocked(fetchRemoteStatus).mockResolvedValue({
      ok: true,
      configured: true,
      generated_at: new Date().toISOString(),
      host: 'streamworks-pipeline',
      active_job: {
        kind: 'full-validation',
        status: 'running',
        preset: 'overnight',
        progress: {
          completed: 750,
          total: 40687,
          percent: 1.84,
          valid: 151,
          invalid: 599,
        },
      },
      catalog: { functional: 5826, normalized: 40687 },
      cache: { entries: 750, valid: 151, invalid: 599 },
      system: { disk_percent: 7, disk_free_bytes: 1 },
      last_pipeline: { status: 'ok', duration: '0h09m' },
    })

    render(<RemoteStatusPanel backendReady={true} backendState={null} />)

    await waitFor(() => expect(screen.getByText('Full-validation exaustiva')).toBeInTheDocument())
    expect(screen.getByText('1,84%')).toBeInTheDocument()
    expect(screen.getByText('151 válidas')).toBeInTheDocument()
    expect(screen.getByText('5.826')).toBeInTheDocument()
    expect(screen.getByText('40.687')).toBeInTheDocument()
    expect(fetchRemoteStatus).toHaveBeenCalledTimes(1)
  })

  it('explica quando o status remoto está indisponível', async () => {
    vi.mocked(fetchRemoteStatus).mockResolvedValue({
      ok: false,
      configured: false,
      error: 'status remoto não configurado',
    })

    render(<RemoteStatusPanel
      backendReady={true}
      backendState={{
        ok: true,
        dashboard: '',
        hls_proxy: true,
        backend_mode: 'docker-local',
        mpv: { running: false, socket: '' },
      }}
    />)

    await waitFor(() => expect(screen.getByText('Docker local')).toBeInTheDocument())
    expect(screen.getByText(/nenhum backend remoto configurado/i)).toBeInTheDocument()
  })

  it('avisa no Hub quando o Telegram está indisponível', async () => {
    vi.mocked(fetchRemoteStatus).mockResolvedValue({
      ok: true,
      configured: true,
      generated_at: new Date().toISOString(),
      host: 'streamworks-pipeline',
      active_job: null,
      catalog: { functional: 1, normalized: 1 },
      cache: { entries: 1, valid: 1, invalid: 0 },
      system: { disk_percent: 7, disk_free_bytes: 1 },
      telegram: { status: 'outage', consecutive_failures: 7, outage_since: new Date().toISOString() },
    })

    render(<RemoteStatusPanel backendReady={true} backendState={null} />)

    const badge = await screen.findByRole('status')
    expect(badge).toHaveTextContent('Telegram indisponível')
    expect(badge).toHaveTextContent('7 falhas')
  })

  it('mostra Telegram instável sem contagem e some quando ok', async () => {
    vi.mocked(fetchRemoteStatus).mockResolvedValue({
      ok: true,
      configured: true,
      generated_at: new Date().toISOString(),
      host: 'h',
      active_job: null,
      telegram: { status: 'degraded' },
    })
    const { unmount } = render(<RemoteStatusPanel backendReady={true} backendState={null} />)
    expect(await screen.findByRole('status')).toHaveTextContent('Telegram instável')
    unmount()

    vi.mocked(fetchRemoteStatus).mockResolvedValue({
      ok: true,
      configured: true,
      generated_at: new Date().toISOString(),
      host: 'h',
      active_job: null,
      telegram: { status: 'ok' },
    })
    render(<RemoteStatusPanel backendReady={true} backendState={null} />)
    await waitFor(() => expect(fetchRemoteStatus).toHaveBeenCalled())
    expect(screen.queryByText(/Telegram/)).not.toBeInTheDocument()
  })
})

describe('RemoteStatusPanel - COV-07: bordas', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  const base = { ok: true, configured: true, host: '', catalog: {}, cache: {}, system: {} }

  it('job diário rodando sem preset, idade em minutos e pipeline anterior com falha', async () => {
    vi.mocked(fetchRemoteStatus).mockResolvedValue({
      ...base,
      generated_at: new Date().toISOString(),
      active_job: { kind: 'daily', status: 'running', preset: '', started_at: new Date(Date.now() - 5 * 60_000).toISOString() },
      last_pipeline: { status: 'failed', duration: '' },
    } as never)
    render(<RemoteStatusPanel backendReady backendState={null} />)
    expect(await screen.findByText('Pipeline diário')).toBeInTheDocument()
    expect(screen.getByText('Preset overnight · iniciado há 5min')).toBeInTheDocument()
    expect(screen.getByText(/Servidor remoto · streamworks/)).toBeInTheDocument()
    expect(screen.getByText('failed')).toBeInTheDocument()
    expect(screen.getByLabelText('Status do servidor remoto')).toHaveClass('border-sky-400/25')
  })

  it('leitura velha fica âmbar; tipo de job desconhecido mostra o nome cru', async () => {
    vi.mocked(fetchRemoteStatus).mockResolvedValue({
      ...base,
      generated_at: new Date(Date.now() - 3 * 3600_000).toISOString(),
      active_job: { kind: 'retention', status: 'done' },
    } as never)
    render(<RemoteStatusPanel backendReady backendState={null} />)
    expect(await screen.findByText('retention')).toBeInTheDocument()
    expect(screen.getByText('Última leitura há 3h')).toBeInTheDocument()
    expect(screen.getByLabelText('Status do servidor remoto')).toHaveClass('border-amber-400/25')
    expect(screen.getByText('—')).toBeInTheDocument()
  })

  it('sem job: servidor pronto, data inválida aparece crua e Telegram instável', async () => {
    vi.mocked(fetchRemoteStatus).mockResolvedValue({
      ...base,
      generated_at: 'ontem',
      telegram: { status: 'degraded', consecutive_failures: 3, outage_since: new Date(Date.now() - 30_000).toISOString() },
      last_pipeline: { status: 'ok', duration: '0h12m' },
    } as never)
    render(<RemoteStatusPanel backendReady backendState={null} />)
    expect(await screen.findByText('Servidor pronto')).toBeInTheDocument()
    expect(screen.getByText('Última leitura ontem')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(/Telegram instável · 3 falhas desde há \d+s/)
    expect(screen.getByText('OK')).toBeInTheDocument()
    expect(screen.getByText('0h12m')).toBeInTheDocument()
  })

  it('Telegram fora do ar fica vermelho; sem data mostra "sem atualização"', async () => {
    vi.mocked(fetchRemoteStatus).mockResolvedValue({ ...base, telegram: { status: 'outage' } } as never)
    render(<RemoteStatusPanel backendReady backendState={null} />)
    expect(await screen.findByRole('status')).toHaveTextContent('Telegram indisponível')
    expect(screen.getByRole('status')).toHaveClass('text-rose-200')
    expect(screen.getByText('Atualizado sem atualização')).toBeInTheDocument()
  })

  it('erro de rede vira mensagem e "Tentar novamente" consulta de novo', async () => {
    vi.mocked(fetchRemoteStatus)
      .mockRejectedValueOnce(new Error('ECONNREFUSED'))
      .mockRejectedValueOnce('texto')
    render(<RemoteStatusPanel backendReady backendState={null} />)
    expect(await screen.findByText('ECONNREFUSED')).toBeInTheDocument()
    screen.getByRole('button', { name: 'Tentar novamente' }).click()
    expect(await screen.findByText('Falha ao consultar o servidor remoto')).toBeInTheDocument()
  })

  it('sem backend não consulta e explica a espera', () => {
    render(<RemoteStatusPanel backendReady={false} backendState={null} />)
    expect(fetchRemoteStatus).not.toHaveBeenCalled()
    expect(screen.getByText('Aguardando a configuração da playlist remota.')).toBeInTheDocument()
  })

  it('processo local sem remoto para de consultar a cada 30 s', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    try {
      vi.mocked(fetchRemoteStatus).mockResolvedValue({ ok: false, configured: false } as never)
      render(<RemoteStatusPanel backendReady backendState={{ ok: true, dashboard: '', backend_mode: 'process' } as never} />)
      expect(await screen.findByText('Processo local')).toBeInTheDocument()
      await act(async () => { await vi.advanceTimersByTimeAsync(90_000) })
      expect(fetchRemoteStatus).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })
})
