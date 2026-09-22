import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import OperationsPanel from './OperationsPanel'

vi.mock('./RemoteStatusPanel', () => ({
  default: ({ backendReady }: { backendReady: boolean }) => (
    <div data-testid="remote-status">remote {backendReady ? 'ready' : 'starting'}</div>
  ),
}))

vi.mock('./StatusOverview', () => ({
  default: (props: { backendReady: boolean }) => (
    <div data-testid="status-overview">status {props.backendReady ? 'ready' : 'starting'}</div>
  ),
}))

describe('OperationsPanel', () => {
  const baseProps = {
    categories: [],
    backendState: null,
    backendReady: true,
    mpvAvailable: false,
    onPlaylistUpdated: vi.fn(),
  }

  it('renderiza header e subtítulo', () => {
    render(<OperationsPanel {...baseProps} />)
    expect(screen.getByText('Operações')).toBeTruthy()
    expect(screen.getByText(/Rede, VPN, agendamentos/)).toBeTruthy()
  })

  it('não mostra alerta quando não há backendError', () => {
    render(<OperationsPanel {...baseProps} />)
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('mostra alerta quando backendError está presente', () => {
    render(<OperationsPanel {...baseProps} backendError="Falha ao conectar" />)
    const alert = screen.getByRole('alert')
    expect(alert.textContent).toContain('Falha ao conectar')
  })
})
