import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { activateRun, fetchRunHistory } from '@/api/client'
import type { RunHistoryEntry } from '@/types'
import RunHistoryPanel from './RunHistoryPanel'

vi.mock('@/api/client', () => ({
  fetchRunHistory: vi.fn(),
  activateRun: vi.fn(),
}))

describe('RunHistoryPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('bloqueia publicação de run reprovado pelo quality gate', async () => {
    vi.mocked(fetchRunHistory).mockResolvedValue({
      ok: true,
      runs: [{
        run_id: 'run-rejected',
        kind: 'full',
        preset: 'sweet-full',
        status: 'failed',
        exit_code: 1,
        started_at: '2026-09-18T01:00:00Z',
        finished_at: '2026-09-18T03:00:00Z',
        duration: '2h00m',
        results: null,
        quality: {
          ok: false,
          errors: ['transient_pct acima do teto'],
          transient_pct: 20,
          held_pct: 0,
          gate_mode: 'enforcing',
          gate_max_transient_pct: 15,
          valid_drop_pct: null,
        },
        connection: null,
        has_snapshot: true,
        is_active: false,
      }],
    })

    render(<RunHistoryPanel backendReady={true} />)

    const run = await screen.findByText('Full-validation')
    expect(run).toBeInTheDocument()
    await screen.getByRole('button', { name: /full-validation/i }).click()
    await waitFor(() => {
      expect(screen.getByText(/publicação bloqueada/i)).toBeInTheDocument()
    })
    expect(screen.queryByRole('button', { name: /usar esta playlist/i })).not.toBeInTheDocument()
  })

  it('não consulta sem backend e mostra erro ou lista vazia', async () => {
    const { rerender } = render(<RunHistoryPanel backendReady={false} />)
    expect(screen.getByLabelText('Carregando histórico de runs')).toBeInTheDocument()
    expect(fetchRunHistory).not.toHaveBeenCalled()

    vi.mocked(fetchRunHistory).mockRejectedValueOnce(new Error('offline'))
    rerender(<RunHistoryPanel backendReady={true} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('offline')
  })

  it('usa mensagem padrão para erro desconhecido e lista vazia', async () => {
    vi.mocked(fetchRunHistory).mockRejectedValueOnce('x')
    const first = render(<RunHistoryPanel backendReady={true} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Falha ao consultar o histórico')
    first.unmount()

    vi.mocked(fetchRunHistory).mockResolvedValueOnce({ ok: true, runs: [] })
    render(<RunHistoryPanel backendReady={true} />)
    expect(await screen.findByText(/Nenhuma execução registrada/)).toBeInTheDocument()
  })

  it('detalha runs, conexão e rótulos de status', async () => {
    vi.mocked(fetchRunHistory).mockResolvedValue({
      ok: true,
      runs: [
        run('run-active-000001', {
          kind: 'daily',
          status: 'ok',
          is_active: true,
          results: { total: 1200, valid: 1000, published: 900, invalid: 200, cache_hits: 50 },
          quality: { ...quality, errors: ['aviso leve'] },
          connection: {
            collected_at: 'data-invalida',
            egress: { ip: '1.2.3.4', city: 'Berlim', country: 'DE', asn_organization: 'Mullvad', mullvad_exit_ip: true },
            vpn: { client_status: 'Connected', default_interface: 'wg0' },
            dns: { resolv_conf: ['10.0.0.1', '10.0.0.2'], unbound: true },
            proxy: { tor_socks: true },
          },
        }),
        run('run-plain-000002', {
          kind: 'custom',
          status: 'running',
          finished_at: null,
          duration: null,
          has_snapshot: false,
          connection: { hostname: 'host-a', vpn: { client: 'mullvad_vpn' }, dns: { unbound: false } },
        }),
        run('run-tunnel-00003', {
          status: 'skipped',
          connection: { vpn: { active: true }, proxy: { http_proxy: 'http://proxy:8080' } },
        }),
        run('run-mystery-0004', { status: 'unknown', connection: {} }),
      ],
    })
    render(<RunHistoryPanel backendReady={true} />)

    expect(await screen.findByText('Pipeline diário')).toBeInTheDocument()
    expect(screen.getByText('● no ar agora')).toBeInTheDocument()
    expect(screen.getByText('concluído')).toBeInTheDocument()
    expect(screen.getByText('em execução')).toBeInTheDocument()
    expect(screen.getByText('ignorado')).toBeInTheDocument()
    expect(screen.getByText('unknown')).toBeInTheDocument()
    expect(screen.getByText('1.000')).toBeInTheDocument()
    expect(screen.getByText('5.0%')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Pipeline diário/ }))
    expect(screen.getByText('• aviso leve')).toBeInTheDocument()
    expect(screen.getByText(/publicada atualmente/)).toBeInTheDocument()
    expect(screen.getByTitle('ON · túnel · Connected')).toBeInTheDocument()
    expect(screen.getByTitle('1.2.3.4 · Berlim / DE')).toBeInTheDocument()
    expect(screen.getByTitle('Mullvad')).toBeInTheDocument()
    expect(screen.getByTitle('wg0')).toBeInTheDocument()
    expect(screen.getByTitle('10.0.0.1, 10.0.0.2')).toBeInTheDocument()
    expect(screen.getByTitle('respondendo')).toBeInTheDocument()
    expect(screen.getByTitle('SOCKS/Tor')).toBeInTheDocument()
    expect(screen.getByTitle('data-invalida')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /custom/ }))
    expect(screen.queryByText('• aviso leve')).not.toBeInTheDocument()
    expect(screen.getByText(/Sem snapshot em disco/)).toBeInTheDocument()
    expect(screen.getByTitle('desligada · egress direto')).toBeInTheDocument()
    expect(screen.getByTitle('host-a')).toBeInTheDocument()
    expect(screen.getByTitle('sem resposta')).toBeInTheDocument()
    expect(screen.getByTitle('direto')).toBeInTheDocument()
    expect(screen.getAllByTitle('—').length).toBeGreaterThan(3)

    fireEvent.click(screen.getByRole('button', { name: /ignorado/ }))
    expect(screen.getByTitle('ON · túnel')).toBeInTheDocument()
    expect(screen.getByTitle('http://proxy:8080')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /unknown/ }))
    expect(screen.getByTitle('sem túnel detectado')).toBeInTheDocument()
  })

  it('mostra o run esperando o lock dos jobs pesados e o motivo do pulo (PIPE-04)', async () => {
    vi.mocked(fetchRunHistory).mockResolvedValue({
      ok: true,
      runs: [
        run('run-vod-waiting01', {
          kind: 'vod',
          preset: 'vod',
          status: 'running',
          finished_at: null,
          duration: null,
          lock_wait: { since: '2026-12-10T12:00:01Z', holder: 'full f1 desde 2026-12-10 12:00' },
        }),
        run('run-daily-skip01', {
          kind: 'daily',
          status: 'skipped',
          exit_code: 75,
          reason: 'lock_busy',
        }),
        run('run-full-late001', { lock_waited_s: 4500, reason: 'outro_motivo' }),
        run('run-full-quick01', { lock_waited_s: 42 }),
        run('run-full-short01', { lock_waited_s: 600, lock_wait: { since: 'x', holder: null }, status: 'running' }),
      ],
    })
    render(<RunHistoryPanel backendReady={true} />)

    expect(await screen.findByText('Pipeline VOD')).toBeInTheDocument()
    expect(screen.getAllByText('aguardando lock')).toHaveLength(2)
    expect(screen.getByText('lock com full f1 desde 2026-12-10 12:00')).toBeInTheDocument()
    expect(screen.getByText('lock com outro job')).toBeInTheDocument()
    expect(screen.getByText('outro job pesado em execução')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /run-full-lat/ }))
    expect(screen.getByText('1h15')).toBeInTheDocument()
    expect(screen.getByText('outro_motivo')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /run-full-qui/ }))
    expect(screen.getByText('42s')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /run-full-sho/ }))
    expect(screen.getByText('10 min')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /run-daily-sk/ }))
    // No cabeçalho e no detalhe "Motivo".
    expect(screen.getAllByText('outro job pesado em execução')).toHaveLength(2)
  })

  it('publica run aprovado após confirmação e trata falhas', async () => {
    const onPlaylistUpdated = vi.fn()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
    vi.mocked(fetchRunHistory).mockResolvedValue({ ok: true, runs: [run('run-ok-00000001')] })
    render(<RunHistoryPanel backendReady={true} onPlaylistUpdated={onPlaylistUpdated} />)

    fireEvent.click(await screen.findByRole('button', { name: /Full-validation/ }))
    const publish = screen.getByRole('button', { name: 'Usar esta playlist no frontend' })

    fireEvent.click(publish)
    expect(activateRun).not.toHaveBeenCalled()

    let resolve: (value: { ok: boolean }) => void = () => {}
    vi.mocked(activateRun).mockReturnValueOnce(new Promise(done => { resolve = done }))
    fireEvent.click(publish)
    expect(await screen.findByRole('button', { name: /Publicando/ })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: /Publicando/ }))
    resolve({ ok: true })
    await waitFor(() => expect(onPlaylistUpdated).toHaveBeenCalledTimes(1))
    expect(activateRun).toHaveBeenCalledTimes(1)

    vi.mocked(activateRun).mockResolvedValueOnce({ ok: false, error: 'hash divergente' })
    fireEvent.click(await screen.findByRole('button', { name: 'Usar esta playlist no frontend' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('hash divergente')

    vi.mocked(activateRun).mockResolvedValueOnce({ ok: false })
    fireEvent.click(screen.getByRole('button', { name: 'Usar esta playlist no frontend' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Não foi possível publicar este run'))

    vi.mocked(activateRun).mockRejectedValueOnce(new Error('timeout'))
    fireEvent.click(screen.getByRole('button', { name: 'Usar esta playlist no frontend' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('timeout'))

    vi.mocked(activateRun).mockRejectedValueOnce('x')
    fireEvent.click(screen.getByRole('button', { name: 'Usar esta playlist no frontend' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Falha ao publicar o run selecionado'))
    expect(confirm).toHaveBeenCalledTimes(6)
    expect(onPlaylistUpdated).toHaveBeenCalledTimes(1)
  })
})

const quality = {
  ok: true,
  errors: [],
  transient_pct: 5,
  held_pct: 0,
  gate_mode: 'enforcing',
  gate_max_transient_pct: 15,
  valid_drop_pct: null,
}

function run(run_id: string, overrides: Partial<RunHistoryEntry> = {}): RunHistoryEntry {
  return {
    run_id,
    kind: 'full',
    preset: 'sweet-full',
    status: 'completed',
    exit_code: 0,
    started_at: '2026-09-18T01:00:00Z',
    finished_at: '2026-09-18T03:00:00Z',
    duration: '2h00m',
    results: null,
    quality: null,
    connection: null,
    has_snapshot: true,
    is_active: false,
    ...overrides,
  }
}
