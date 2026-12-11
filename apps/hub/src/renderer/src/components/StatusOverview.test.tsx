import { render, screen } from '@testing-library/react'
import { useState } from 'react'
import type { ComponentProps } from 'react'
import type { OperationsTab } from '@/lib/routes'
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

vi.mock('./RunInsightsPanel', () => ({
  default: () => <div>Insights mock</div>,
}))

vi.mock('./RunHistoryPanel', () => ({
  default: () => <div>Execuções mock</div>,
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

type HarnessProps = Omit<ComponentProps<typeof StatusOverview>, 'tab' | 'onTabChange'> & { initialTab?: OperationsTab }

/** A aba vem da rota no App; aqui o estado local faz o papel da URL. */
function Harness({ initialTab = 'overview', ...props }: HarnessProps) {
  const [tab, setTab] = useState<OperationsTab>(initialTab)
  return <StatusOverview {...props} tab={tab} onTabChange={setTab} />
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
      <Harness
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
    expect(deep).toHaveTextContent('3 runs · 16.046 válidos (31,3%) · pipeline 2h 30min')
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
      <Harness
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
    await user.click(screen.getByRole('link', { name: 'Validar' }))
    await user.click(screen.getByRole('button', { name: /ver log/i }))
    expect(screen.getByText('line 1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /cancelar/i })).toBeDisabled()
    expect(cancelRefresh).not.toHaveBeenCalled()

    await user.click(screen.getByRole('link', { name: 'Pipeline' }))
    expect(screen.getByText('Pipeline mock')).toBeDisabled()
    expect(onPlaylistUpdated).not.toHaveBeenCalled()

    await user.click(screen.getByRole('link', { name: 'Kodi' }))
    expect(screen.getByText(/kodi mock waiting/i)).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'Estatísticas' }))
    expect(screen.getByText('Stats mock true')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Estatísticas' })).toHaveAttribute('aria-current', 'page')
  })
})

describe('StatusOverview - COV-07: bordas', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(fetchValidationPresets).mockResolvedValue({ ok: false, default: '', presets: [] })
    mockRefreshState()
  })

  function renderOverview(props: Partial<HarnessProps> = {}) {
    return render(
      <Harness
        categories={categories}
        backendState={backendState}
        backendReady={true}
        mpvAvailable={true}
        activeCategory="esportes"
        {...props}
      />,
    )
  }

  it.each([
    [-1, 'Lista: —', 'text-emerald-300'],
    [600, 'Lista: 10min atrás', 'text-emerald-300'],
    [7_200, 'Lista: 2h atrás', 'text-emerald-300'],
    [50_000, 'Lista: 13h atrás', 'text-amber-300'],
    [300_000, 'Lista: 3d atrás', 'text-red-300'],
  ])('idade da lista %is vira "%s" com a cor certa', (age, label, tone) => {
    mockRefreshState({ status: { ok: true, functional_exists: true, normalized_exists: true, mtime: 1, age_seconds: age } })
    renderOverview()
    expect(screen.getByText(label)).toHaveClass(tone)
  })

  it('sem status ainda mostra reticências; sem "todos" soma as categorias sem destaque', () => {
    mockRefreshState({ status: null })
    renderOverview({
      categories: [
        { slug: 'destaque', title: 'Destaque', count: 24 },
        { slug: 'esportes', title: 'Esportes', count: 100 },
        { slug: 'noticias', title: 'Notícias', count: 50 },
      ],
      backendState: { ...backendState, dashboard: undefined } as never,
    })
    expect(screen.getByText('Lista: …')).toBeInTheDocument()
    expect(screen.getByText('150')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /dashboard/i })).toHaveAttribute('title', 'Abrir dashboard Python')
  })

  it('presets: falha ou lista vazia mantém os de reserva; default ausente cai no primeiro', async () => {
    vi.mocked(fetchValidationPresets).mockRejectedValueOnce(new Error('aquecendo'))
    const first = renderOverview({ initialTab: 'validate' })
    expect(await screen.findByRole('button', { name: /^rápido/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /validar com rápido/i })).toBeInTheDocument()
    first.unmount()

    vi.mocked(fetchValidationPresets).mockResolvedValueOnce({
      ok: true,
      default: 'inexistente',
      presets: [
        { id: 'turbo', label: 'Turbo', hint: '', workers: 96, timeout: 4 },
        { id: 'max', label: 'Máximo', hint: '', workers: 128, timeout: 4 },
      ],
    })
    renderOverview({ initialTab: 'validate' })
    expect(await screen.findByRole('button', { name: /validar com turbo/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^rápido/i })).not.toBeInTheDocument()
  })

  it('validação que falhou abre o log com as últimas linhas; cancelada fica âmbar', () => {
    const log = ['l1', 'l2', 'l3', 'l4', 'l5', 'l6', 'l7', 'l8']
    mockRefreshState({ validateStatus: { ok: true, running: true, log } })
    const { unmount, rerender } = renderOverview({ initialTab: 'validate' })
    expect(screen.queryByText('l8')).not.toBeInTheDocument()
    // O job termina com erro: o log abre sozinho.
    mockRefreshState({ validateStatus: { ok: true, running: false, log, exitcode: 2 } })
    rerender(
      <Harness categories={categories} backendState={backendState} backendReady mpvAvailable activeCategory="esportes" initialTab="validate" />,
    )
    expect(screen.getByText('✗ falhou')).toHaveClass('text-red-400')
    // Só as seis últimas linhas.
    expect(screen.queryByText('l2')).not.toBeInTheDocument()
    expect(screen.getByText('l3')).toBeInTheDocument()
    expect(screen.getByText('l8')).toBeInTheDocument()
    unmount()

    mockRefreshState({ validateStatus: { ok: true, running: false, log, exitcode: -15, cancelled: true } })
    renderOverview({ initialTab: 'validate' })
    expect(screen.getByText('⊘ cancelado')).toHaveClass('text-amber-400')
  })

  it('Ctrl+clique numa aba deixa o navegador abrir em outra guia', async () => {
    const user = userEvent.setup()
    renderOverview()
    await user.keyboard('{Control>}')
    await user.click(screen.getByRole('link', { name: 'Insights' }))
    await user.keyboard('{/Control}')
    expect(screen.queryByText('Insights mock')).not.toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Insights' }))
    expect(screen.getByText('Insights mock')).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Execuções' }))
    expect(screen.getByText('Execuções mock')).toBeInTheDocument()
  })

  it('cancelar a validação em andamento com o backend pronto chama o hook', async () => {
    const user = userEvent.setup()
    const cancelRefresh = vi.fn()
    mockRefreshState({ isRefreshing: true, cancelRefresh, validateStatus: { ok: true, running: true, log: [] } })
    renderOverview({ initialTab: 'validate' })
    await user.click(screen.getByRole('button', { name: /cancelar/i }))
    expect(cancelRefresh).toHaveBeenCalledTimes(1)
  })
})
