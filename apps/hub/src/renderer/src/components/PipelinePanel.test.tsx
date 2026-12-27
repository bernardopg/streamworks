import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PipelinePanel from './PipelinePanel'
import { apiFetch, apiUpdate, apiValidateVod, cancelJob, fetchValidateStatus } from '@/api/client'

vi.mock('@/api/client', () => ({
  apiUpdate: vi.fn(),
  apiFetch: vi.fn(),
  apiMerge: vi.fn(),
  apiNormalize: vi.fn(),
  apiProfiles: vi.fn(),
  apiArchive: vi.fn(),
  apiDashboard: vi.fn(),
  apiValidateVod: vi.fn(),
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

  it('monta o Cinema pela tela, sem linha de comando', async () => {
    vi.mocked(apiValidateVod).mockResolvedValue({ ok: false, message: 'playlist VOD não encontrada' })
    render(<PipelinePanel />)
    fireEvent.click(screen.getByRole('button', { name: /^filmes e séries/i }))
    expect(apiValidateVod).toHaveBeenCalledTimes(1)
    expect(await screen.findByText(/playlist VOD não encontrada/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^filmes e séries/i })).toHaveClass('text-red-300')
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

describe('PipelinePanel - COV-07: caminhos de erro do acompanhamento', () => {
  const idle = { ok: true, running: false, job_id: 'pipeline-1', log: [], exitcode: 0 }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    vi.mocked(apiUpdate).mockResolvedValue({ ok: true, job_id: 'pipeline-1' })
    vi.mocked(fetchValidateStatus).mockResolvedValue(idle)
    vi.mocked(cancelJob).mockResolvedValue({ ok: true })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.resetAllMocks()
  })

  // Avança o polling dentro de act, para o React aplicar o estado do status.
  async function tick(ms: number) {
    await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  }

  async function startUpdate() {
    render(<PipelinePanel />)
    await waitFor(() => expect(fetchValidateStatus).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole('button', { name: /update/i }))
    await screen.findByText(/job iniciado/i)
  }

  it('outro job no status encerra o acompanhamento com erro', async () => {
    await startUpdate()
    vi.mocked(fetchValidateStatus).mockResolvedValue({ ...idle, running: true, job_id: 'outro' })
    await tick(1200)
    expect(screen.getByText(/o backend iniciou outra operação/)).toBeInTheDocument()
    const update = screen.getByRole('button', { name: /update/i })
    expect(update).toHaveClass('text-red-300')
    expect(update).toBeEnabled()
  })

  it('tolera duas falhas do status e desiste na terceira', async () => {
    await startUpdate()
    vi.mocked(fetchValidateStatus).mockRejectedValue(new Error('conexão recusada'))
    await tick(1200 * 2)
    expect(screen.queryByText(/falha ao acompanhar/)).not.toBeInTheDocument()
    await tick(1200)
    expect(screen.getByText('[error] falha ao acompanhar o backend: conexão recusada')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /update/i })).toHaveClass('text-red-300')
  })

  it('log novo entra aos poucos; job cancelado fica âmbar e não avisa conclusão', async () => {
    const onJobComplete = vi.fn()
    render(<PipelinePanel onJobComplete={onJobComplete} />)
    await waitFor(() => expect(fetchValidateStatus).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole('button', { name: /update/i }))
    await screen.findByText(/job iniciado/i)
    vi.mocked(fetchValidateStatus).mockResolvedValue({ ...idle, running: true, log: ['[warn] fonte lenta'] })
    await tick(1200)
    expect(screen.getByText('[warn] fonte lenta')).toHaveClass('text-amber-400')
    vi.mocked(fetchValidateStatus).mockResolvedValue({ ...idle, running: false, log: ['[warn] fonte lenta', 'linha crua'], exitcode: 1, cancelled: true })
    await tick(1200)
    expect(screen.getByText('linha crua')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /update/i })).toHaveClass('text-amber-300')
    expect(onJobComplete).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'ocultar log' }))
    expect(screen.queryByText('linha crua')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'ver log' }))
    expect(screen.getByText('linha crua')).toBeInTheDocument()
  })

  it.each([
    [{ ok: false }, '[error] falhou ao iniciar'],
    [new Error('backend fora'), '[error] backend fora'],
    ['recusado', '[error] recusado'],
  ])('falha ao iniciar o step (%s) marca erro', async (outcome, message) => {
    if (outcome instanceof Error || typeof outcome === 'string') vi.mocked(apiUpdate).mockRejectedValue(outcome)
    else vi.mocked(apiUpdate).mockResolvedValue(outcome as never)
    render(<PipelinePanel />)
    await waitFor(() => expect(fetchValidateStatus).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole('button', { name: /update/i }))
    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /update/i })).toHaveClass('text-red-300')
  })

  it.each([
    ['validate', '[info] operação validate em andamento'],
    [undefined, '[info] operação externa em andamento'],
  ])('operação %s já rodando no backend aparece como externa', async (preset, message) => {
    vi.mocked(fetchValidateStatus).mockResolvedValue({ ok: true, running: true, preset, job_id: 'job-x', log: ['[info] já rodando'] } as never)
    render(<PipelinePanel />)
    expect(await screen.findByText('Outra operação do backend está em andamento')).toBeInTheDocument()
    expect(screen.getByText(message)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /update/i })).toBeDisabled()
  })

  it('cancelar sem id, recusado ou com erro de rede só registra no log', async () => {
    vi.mocked(fetchValidateStatus).mockResolvedValue({ ok: true, running: true, preset: 'update', log: [] } as never)
    const { unmount } = render(<PipelinePanel />)
    fireEvent.click(await screen.findByRole('button', { name: /cancelar/i }))
    expect(await screen.findByText(/identificador da operação indisponível/)).toBeInTheDocument()
    expect(cancelJob).not.toHaveBeenCalled()
    unmount()

    vi.mocked(fetchValidateStatus).mockResolvedValue({ ok: true, running: true, preset: 'update', job_id: 'pipeline-1', log: [] })
    vi.mocked(cancelJob).mockResolvedValueOnce({ ok: false }).mockResolvedValueOnce({ ok: false, message: 'já terminou' }).mockRejectedValueOnce('rede caiu')
    render(<PipelinePanel />)
    const cancel = await screen.findByRole('button', { name: /cancelar/i })
    fireEvent.click(cancel)
    expect(await screen.findByText('[error] não foi possível cancelar')).toBeInTheDocument()
    fireEvent.click(cancel)
    expect(await screen.findByText('[error] já terminou')).toBeInTheDocument()
    fireEvent.click(cancel)
    expect(await screen.findByText('[error] rede caiu')).toBeInTheDocument()
  })
})
