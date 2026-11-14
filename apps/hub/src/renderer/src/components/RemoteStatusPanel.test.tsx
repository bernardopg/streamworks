import { render, screen, waitFor } from '@testing-library/react'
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
    expect(screen.getByText('1.84%')).toBeInTheDocument()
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
