import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RunInsightsPanel from './RunInsightsPanel'
import { fetchRunInsights } from '@/api/client'

vi.mock('@/api/client', () => ({
  fetchRunInsights: vi.fn(),
}))

const mockFetch = vi.mocked(fetchRunInsights)

describe('RunInsightsPanel', () => {
  beforeEach(() => mockFetch.mockReset())
  afterEach(() => vi.clearAllMocks())

  it('renderiza contadores de logo e categorias canônicas quando o run tem dados', async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      date: '2026-07-25',
      logos: {
        sibling_reuse_enabled: true,
        reused_from_sibling: 1026,
        streams_with_accessible_logo: 8200,
        streams_with_logo_after_reuse: 9226,
        adopted_logos: 150,
      },
      categories: {
        canonical_groups: true,
        canonical_groups_applied: 14800,
        distinct_groups: 3,
        top_groups: [['Brasil', 3670], ['Esportes', 2200]],
      },
    })

    render(<RunInsightsPanel backendReady={true} />)

    await waitFor(() => expect(screen.getByText('Run de 2026-07-25')).toBeInTheDocument())
    expect(screen.getByText('+1.026')).toBeInTheDocument()
    expect(screen.getByText('9.226')).toBeInTheDocument()
    expect(screen.getByText('3.670')).toBeInTheDocument()
    expect(screen.getByText('Esportes')).toBeInTheDocument()
  })

  it('mostra mensagem de ausência quando não há relatório', async () => {
    mockFetch.mockResolvedValue({ ok: false })

    render(<RunInsightsPanel backendReady={true} />)

    await waitFor(() =>
      expect(
        screen.getByText(/Sem relatório de enriquecimento disponível/)
      ).toBeInTheDocument()
    )
  })

  it('não busca nada enquanto o backend não está pronto', () => {
    render(<RunInsightsPanel backendReady={false} />)
    expect(mockFetch).not.toHaveBeenCalled()
  })
})
