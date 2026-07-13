import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PipelinePanel from './PipelinePanel'
import { apiFetch, apiUpdate, cancelJob, fetchValidateStatus } from '@/api/client'

vi.mock('@/api/client', () => ({
  apiUpdate: vi.fn(),
  apiFetch: vi.fn(),
  apiMerge: vi.fn(),
  apiNormalize: vi.fn(),
  apiProfiles: vi.fn(),
  apiArchive: vi.fn(),
  apiDashboard: vi.fn(),
  cancelJob: vi.fn(),
  fetchValidateStatus: vi.fn(),
}))

describe('PipelinePanel', () => {
  beforeEach(() => {
    vi.mocked(apiUpdate).mockResolvedValue({ ok: true, job_id: 'pipeline-1' })
    vi.mocked(apiFetch).mockResolvedValue({ ok: false, message: 'fetch falhou' })
    vi.mocked(cancelJob).mockResolvedValue({ ok: true })
    vi.mocked(fetchValidateStatus).mockResolvedValue({
      ok: true,
      running: false,
      job_id: 'pipeline-1',
      log: ['[info] ok'],
      exitcode: 0,
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.resetAllMocks()
  })

  it('executa um step, acompanha polling e marca conclusão', async () => {
    const onJobComplete = vi.fn()
    vi.spyOn(window, 'setInterval').mockImplementation((callback: TimerHandler) => {
      void (callback as () => void)()
      return 1
    })

    render(<PipelinePanel onJobComplete={onJobComplete} />)

    fireEvent.click(screen.getByRole('button', { name: /update/i }))
    expect(apiUpdate).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.getByText(/job iniciado/i)).toBeInTheDocument())

    await waitFor(() => expect(onJobComplete).toHaveBeenCalledTimes(1))
    expect(screen.getByRole('button', { name: /update/i })).not.toBeDisabled()
  })

  it('mostra erro quando o backend recusa iniciar um step', async () => {
    render(<PipelinePanel />)

    fireEvent.click(screen.getByRole('button', { name: /^fetch$/i }))

    expect(apiFetch).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.getByText(/fetch falhou/i)).toBeInTheDocument())
  })

  it('desabilita ações quando o backend é incompatível ou está offline', () => {
    render(<PipelinePanel disabled />)

    expect(screen.getByRole('button', { name: /update/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /^fetch$/i })).toBeDisabled()
  })

  it('cancela somente o job de pipeline exibido', async () => {
    vi.mocked(fetchValidateStatus).mockResolvedValue({
      ok: true,
      running: true,
      preset: 'update',
      job_id: 'pipeline-1',
      log: [],
    })

    render(<PipelinePanel />)
    const cancel = await screen.findByRole('button', { name: /cancelar/i })
    fireEvent.click(cancel)

    await waitFor(() => expect(cancelJob).toHaveBeenCalledWith('pipeline-1'))
  })
})
