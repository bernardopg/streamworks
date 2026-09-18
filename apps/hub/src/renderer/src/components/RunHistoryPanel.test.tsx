import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchRunHistory } from '@/api/client'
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
})
