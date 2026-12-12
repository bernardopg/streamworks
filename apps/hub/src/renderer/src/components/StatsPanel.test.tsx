import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { StatsResponse } from '@/api/client'

// COV-07: bordas dos dados do StatsPanel (zero, nulo, ausente, muito grande).
const fetchStats = vi.hoisted(() => vi.fn())
vi.mock('@/api/client', () => ({ fetchStats }))
// Sem adiar: o efeito roda na hora e o teste não depende de idle callback.
vi.mock('@/lib/deferEffect', () => ({ deferEffect: (task: () => unknown) => { void task(); return () => {} } }))

import StatsPanel from './StatsPanel'

function stats(overrides: Partial<NonNullable<StatsResponse['stats']>> = {}, extra: Partial<StatsResponse> = {}): StatsResponse {
  return {
    ok: true,
    generated: true,
    stats: { today: '2026-12-11', metrics: undefined, ...overrides },
    ...extra,
  } as StatsResponse
}

beforeEach(() => {
  fetchStats.mockReset()
})

describe('StatsPanel - bordas', () => {
  it('sem backend não busca nada', () => {
    render(<StatsPanel backendReady={false} />)
    expect(fetchStats).not.toHaveBeenCalled()
  })

  it('falha com Error ou valor cru mostra a mensagem; Atualizar tenta de novo', async () => {
    fetchStats.mockRejectedValueOnce(new Error('HTTP 502')).mockRejectedValueOnce('timeout')
    render(<StatsPanel backendReady />)
    expect(await screen.findByText('Falha ao carregar estatísticas: HTTP 502')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Atualizar' }))
    expect(await screen.findByText('Falha ao carregar estatísticas: timeout')).toBeInTheDocument()
    expect(fetchStats).toHaveBeenCalledTimes(2)
  })

  it('snapshot ainda não gerado avisa como popular', async () => {
    fetchStats.mockResolvedValue({ ok: true, generated: false })
    render(<StatsPanel backendReady />)
    expect(await screen.findByText(/Nenhum snapshot gerado ainda/)).toBeInTheDocument()
    expect(screen.getByText('Sem histórico de validação ainda.')).toBeInTheDocument()
  })

  it.each([
    ['critical', 'Degradação crítica'],
    ['healthy', 'Catálogo saudável'],
    ['warming', 'Baseline em formação'],
  ])('status %s tem rótulo próprio, sem alertas e sem baseline', async (status, label) => {
    fetchStats.mockResolvedValue(stats({ performance: { status, quality_score: null } as never }))
    render(<StatsPanel backendReady />)
    expect(await screen.findByText(label)).toBeInTheDocument()
    expect(screen.getByText('score —/100 · baseline 0 runs')).toBeInTheDocument()
    expect(screen.queryByRole('list')).not.toBeInTheDocument()
  })

  // AUD-44: a troca deliberada de fontes forma baseline nova; o painel diz o
  // motivo em vez de só "Baseline em formação" ao lado de uma queda de 59%.
  it('baseline nova por mudança de fontes mostra o motivo e quantos runs há', async () => {
    fetchStats.mockResolvedValue(stats({
      performance: {
        status: 'warming_up',
        baseline: { runs: 7, scope: 'compatible_kind', reason: 'config_changed', current_config_runs: 2 },
        alerts: [{ level: 'info', code: 'config_changed', message: 'configuração de fontes mudou' }],
      },
    }))
    render(<StatsPanel backendReady />)
    expect(await screen.findByText('Baseline em formação')).toBeInTheDocument()
    expect(screen.getByText('Baseline nova em formação: as fontes mudaram (2/3 runs)')).toBeInTheDocument()
    expect(screen.getByText('• configuração de fontes mudou')).toBeInTheDocument()
  })

  it('motivo sem contagem de runs e status degradado ainda explica a baseline', async () => {
    fetchStats.mockResolvedValue(stats({
      performance: { status: 'degraded', baseline: { reason: 'config_changed', current_config_runs: null } },
    }))
    render(<StatsPanel backendReady />)
    expect(await screen.findByText('Catálogo degradado')).toBeInTheDocument()
    expect(screen.getByText('Baseline nova em formação: as fontes mudaram')).toBeInTheDocument()
  })

  it('o mínimo de runs vem da baseline, não fixo em 3', async () => {
    fetchStats.mockResolvedValue(stats({
      performance: { status: 'warming_up', baseline: { reason: 'config_changed', current_config_runs: 2, config_min_runs: 4 } },
    }))
    render(<StatsPanel backendReady />)
    expect(await screen.findByText('Baseline nova em formação: as fontes mudaram (2/4 runs)')).toBeInTheDocument()
  })

  it('sem motivo não fala em mudança de fontes', async () => {
    fetchStats.mockResolvedValue(stats({ performance: { status: 'warming_up', baseline: { runs: 1 } } }))
    render(<StatsPanel backendReady />)
    expect(await screen.findByText('Baseline em formação')).toBeInTheDocument()
    expect(screen.queryByText(/as fontes mudaram/)).not.toBeInTheDocument()
  })

  it('métricas parciais caem para zero ou travessão em vez de quebrar', async () => {
    fetchStats.mockResolvedValue(stats({
      metrics: { sources_total: 0, merged_entries: 0, normalized_entries: 0, validated_entries: 0, profiles_total: 0 } as never,
    }))
    render(<StatsPanel backendReady />)
    expect(await screen.findByText('Fontes')).toBeInTheDocument()
    // Sem source_health, performance nem durações.
    expect(screen.getByText('—/—')).toBeInTheDocument()
    expect(screen.getByText('— falhas · — descobertas')).toBeInTheDocument()
    expect(screen.getByText('duração indisponível')).toBeInTheDocument()
    expect(screen.getByText('0,0% dos streams normalizados')).toBeInTheDocument()
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(3)
  })

  it('queda forte vs. execução anterior e fetch com falha pintam de âmbar', async () => {
    fetchStats.mockResolvedValue(stats({
      metrics: { sources_total: 10, merged_entries: 2_500_000, normalized_entries: 1_000_000, validated_entries: 900_000, profiles_total: 3, logos_accessible: 500_000 } as never,
      performance: { status: 'degraded', vs_previous: { valid_delta_pct: -12.5 }, vs_baseline: { valid_delta_pct: 3, success_rate_delta_pp: 0 } } as never,
      source_health: { fetch_ok: 8, fetch_total: 10, fetch_failed: 2, discovered: 0 } as never,
    }))
    render(<StatsPanel backendReady />)
    const previous = await screen.findByText('-12,5%')
    expect(previous.closest('div.rounded-2xl')?.className).toContain('border-amber-400/20')
    expect(screen.getByText('+3,0%')).toBeInTheDocument()
    expect(screen.getByText('+0,0pp na taxa')).toBeInTheDocument()
    expect(screen.getByText('8/10').closest('div.rounded-2xl')?.className).toContain('border-amber-400/20')
    expect(screen.getByText('2.500.000')).toBeInTheDocument()
    expect(screen.getByText('50,0% dos streams normalizados')).toBeInTheDocument()
  })

  it('etapas sem denominador e sem duração mostram o que falta', async () => {
    fetchStats.mockResolvedValue(stats({
      stage_timings: {
        merge: { duration_seconds: 12.25, items: 1_234_567, items_per_second: 100_789.5 },
        logos: { duration_seconds: null, items: null, items_per_second: null },
      } as never,
    }))
    render(<StatsPanel backendReady />)
    expect(await screen.findByText('Pipeline · duração e throughput por etapa')).toBeInTheDocument()
    expect(screen.getByText('12,3s')).toBeInTheDocument()
    expect(screen.getByText('1.234.567 itens · 100.789,5/s')).toBeInTheDocument()
    expect(screen.getByText('—s')).toBeInTheDocument()
    expect(screen.getByText('sem denominador')).toBeInTheDocument()
  })

  it('histórico e ranking coloram por faixa e calculam a taxa ausente', async () => {
    fetchStats.mockResolvedValue(stats(
      {
        history: [
          { date: '2026-12-09', success_rate: 10, valid: 10, total: 100 },
          { date: '2026-12-10', success_rate: 30, valid: 30, total: 100 },
          { date: '2026-12-11', success_rate: 80, valid: 80, total: 100 },
        ] as never,
      },
      {
        latest_validation: {
          total_checked: 900,
          source_ranking: [
            { source: 'boa', valid: 9, total: 10 },
            { source: 'media', valid: 3, total: 10 },
            { source: 'vazia', valid: 0, total: 0 },
          ],
        } as never,
      },
    ))
    const { container } = render(<StatsPanel backendReady />)
    expect(await screen.findByText('última validação: 0/900 vivos')).toBeInTheDocument()
    const fills = Array.from(container.querySelectorAll('rect')).map(rect => rect.getAttribute('fill'))
    expect(fills).toEqual(['#F87171', '#FBBF24', '#34D399'])
    expect(screen.getByText('último: 80,0%')).toBeInTheDocument()
    expect(screen.getByText('90%')).toHaveClass('text-emerald-300')
    expect(screen.getByText('30%')).toHaveClass('text-amber-300')
    expect(screen.getByText('0%')).toHaveClass('text-red-300')
  })

  it('enquanto carrega o botão fica desabilitado', async () => {
    let resolve!: (value: StatsResponse) => void
    fetchStats.mockImplementation(() => new Promise(r => { resolve = r }))
    render(<StatsPanel backendReady />)
    expect(screen.getByRole('button', { name: 'Atualizando…' })).toBeDisabled()
    await act(async () => { resolve(stats()) })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Atualizar' })).toBeEnabled())
  })
})
