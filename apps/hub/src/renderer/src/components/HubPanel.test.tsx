import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import HubPanel, { VERSION } from './HubPanel'

describe('HubPanel', () => {
  it('apresenta as quatro plataformas com versão e ambiente', () => {
    render(<HubPanel backendReady backendState={{ ok: true, mpv: { running: false, socket: '' }, dashboard: '', hls_proxy: true, web_app: true }} onNavigate={() => {}} />)

    expect(screen.getByText('TV & Desktop')).toBeInTheDocument()
    expect(screen.getByText('Web & iOS')).toBeInTheDocument()
    expect(screen.getByText('Android & TV')).toBeInTheDocument()
    expect(screen.getByText('Operações & CLI')).toBeInTheDocument()
    expect(screen.getAllByText(`v${VERSION}`)).toHaveLength(5)
    expect(screen.getByText('Backend pronto')).toBeInTheDocument()
  })

  it('abre biblioteca e operações dentro do Hub', () => {
    const navigate = vi.fn()
    render(<HubPanel backendReady={false} backendState={null} onNavigate={navigate} />)

    fireEvent.click(screen.getByRole('button', { name: /TV & Desktop/ }))
    fireEvent.click(screen.getByRole('button', { name: /Operações & CLI/ }))

    expect(navigate).toHaveBeenNthCalledWith(1, 'destaque')
    expect(navigate).toHaveBeenNthCalledWith(2, '__operations__')
  })
})
