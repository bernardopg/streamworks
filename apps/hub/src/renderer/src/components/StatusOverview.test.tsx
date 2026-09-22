import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { BackendStateResponse, Category } from '@/types'
import StatusOverview from './StatusOverview'
import { fetchValidationPresets } from '@/api/client'
import { usePlaylistRefresh } from '@/hooks/usePlaylistRefresh'

vi.mock('@/api/client', () => ({
  apiBase: () => '',
  fetchValidationPresets: vi.fn(),
}))

vi.mock('@/hooks/usePlaylistRefresh', () => ({
  usePlaylistRefresh: vi.fn(),
}))

vi.mock('./PipelinePanel', () => ({
  default: ({ disabled, onJobComplete }: { disabled?: boolean; onJobComplete?: () => void }) => (
    <button disabled={disabled} onClick={onJobComplete}>Pipeline mock</button>
  ),
}))

vi.mock('./OperationsOverview', () => ({
  default: ({ backendReady }: { backendReady: boolean }) => <div>Visão geral mock {String(backendReady)}</div>,
}))

vi.mock('./StatsPanel', () => ({
  default: ({ embedded }: { embedded?: boolean }) => <div>Stats mock {String(embedded)}</div>,
}))

vi.mock('./KodiPanel', () => ({
  default: ({ backendReady }: { backendReady: boolean }) => (
    <div>Kodi mock {backendReady ? 'ready' : 'waiting'}</div>
  ),
}))

const categories: Category[] = [
  { slug: 'destaque', title: 'Destaque', count: 3 },
  { slug: 'todos', title: 'Todos', count: 12345 },
  { slug: 'esportes', title: 'Esportes', count: 120 },
]

const backendState: BackendStateResponse = {
  ok: true,
  dashboard: '/tmp/dashboard',
  hls_proxy: true,
  mpv: {
    running: true,
    socket: '/tmp/mpv.sock',
    title: 'Canal no mpv',
  },
}

function mockRefreshState(overrides = {}) {
  vi.mocked(usePlaylistRefresh).mockReturnValue({
    status: {
      ok: true,
      functional_exists: true,
      normalized_exists: true,
      mtime: 1,
      age_seconds: 90_000,
    },
    validateStatus: null,
    isRefreshing: false,
    startRefresh: vi.fn(),
    cancelRefresh: vi.fn(),
    ...overrides,
  })
}

describe('StatusOverview', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(fetchValidationPresets).mockResolvedValue({
      ok: true,
      default: 'deep',
      presets: [
        {
          id: 'deep',
          label: 'Profundo',
          hint: '16w · 30s',
          workers: 16,
          timeout: 30,
          description: 'Validação cuidadosa.',
          estimate_seconds: 7200,
          estimate_basis: 'benchmark',
          benchmark: {
            runs: 3,
            validate_seconds: 7200,
            total_seconds: 9000,
            urls: 50000,
            valid: 16046,
            success_rate: 31.25,
            kinds: ['daily'],
            last_date: '2026-09-22',
          },
        },
        {
          id: 'fast',
          label: 'Rápido',
          hint: '64w · 5s',
          workers: 64,
          timeout: 5,
          estimate_seconds: 600,
          estimate_basis: 'deep',
          benchmark: { runs: 1, validate_seconds: 600, total_seconds: null, urls: null, valid: null, success_rate: null, kinds: [], last_date: null },
        },
        { id: 'tor', label: 'Tor', hint: '8w · 30s', workers: 8, timeout: 30, benchmark: null, estimate_seconds: null },
      ],
    })
    mockRefreshState()
  })

  it('mostra métricas, presets do backend e inicia validação com o preset escolhido', async () => {
    const user = userEvent.setup()
    const startRefresh = vi.fn()
    mockRefreshState({ startRefresh })

    render(
      <StatusOverview
        categories={categories}
        backendState={backendState}
        backendReady={true}
        mpvAvailable={true}
        activeCategory="esportes"
        initialTab="validate"
      />,
    )

    expect(screen.getByText('backend ativo')).toBeInTheDocument()
    expect(screen.getByText('proxy pronto')).toBeInTheDocument()
    expect(screen.getByText('mpv disponível')).toBeInTheDocument()
    expect(screen.getByText(/no mpv: canal no mpv/i)).toBeInTheDocument()
    expect(screen.getByText('12,3 mil')).toBeInTheDocument()
    expect(screen.getByText('120')).toBeInTheDocument()
    expect(screen.getByText(/lista: 1d atrás/i)).toBeInTheDocument()

    const deep = await screen.findByRole('button', { name: /^profundo/i })
    expect(deep).toHaveTextContent('Validação cuidadosa.')
    expect(deep).toHaveTextContent('2h 00min validando')
    expect(deep).toHaveTextContent('3 runs · 16.046 válidos (31.3%) · pipeline 2h 30min')
    const fast = screen.getByRole('button', { name: /^rápido/i })
    expect(fast).toHaveTextContent('≈ 10min validando')
    expect(fast).toHaveTextContent('1 run')
    const tor = screen.getByRole('button', { name: /^tor/i })
    expect(tor).toHaveTextContent('sem estimativa')
    expect(tor).toHaveTextContent('sem benchmark')
    await user.click(deep)
    expect(deep).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: /validar com profundo/i }))

    expect(fetchValidationPresets).toHaveBeenCalledTimes(1)
    expect(startRefresh).toHaveBeenCalledWith('deep')
  })

  it('mostra log/cancelamento durante refresh e renderiza abas pipeline/kodi', async () => {
    const user = userEvent.setup()
    const cancelRefresh = vi.fn()
    const onPlaylistUpdated = vi.fn()
    mockRefreshState({
      isRefreshing: true,
      cancelRefresh,
      validateStatus: {
        ok: true,
        running: true,
        preset: 'fast',
        log: ['line 1', 'line 2'],
      },
      status: { ok: true, functional_exists: true, normalized_exists: true, mtime: 1, age_seconds: 1800 },
    })

    render(
      <StatusOverview
        categories={categories}
        backendState={{ ...backendState, hls_proxy: false, mpv: { running: false, socket: '' } }}
        backendReady={false}
        mpvAvailable={false}
        activeCategory="missing"
        onPlaylistUpdated={onPlaylistUpdated}
      />,
    )

    expect(screen.getByText('backend iniciando')).toBeInTheDocument()
    expect(screen.getByText('proxy aguardando')).toBeInTheDocument()
    expect(screen.getByText('mpv não detectado')).toBeInTheDocument()
    expect(screen.queryByText('na seção')).not.toBeInTheDocument()

    expect(screen.getByText('Visão geral mock false')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Validar' }))
    await user.click(screen.getByRole('button', { name: /ver log/i }))
    expect(screen.getByText('line 1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /cancelar/i })).toBeDisabled()
    expect(cancelRefresh).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Pipeline' }))
    expect(screen.getByText('Pipeline mock')).toBeDisabled()
    expect(onPlaylistUpdated).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Kodi' }))
    expect(screen.getByText(/kodi mock waiting/i)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Estatísticas' }))
    expect(screen.getByText('Stats mock true')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Estatísticas' })).toHaveAttribute('aria-current', 'page')
  })
})
