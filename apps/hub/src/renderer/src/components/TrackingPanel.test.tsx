import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cancelTracking, connectTracking, disconnectTracking, fetchTracking, pollTracking, updateTracking } from '@/api/client'
import type { TrackingService } from '@/api/client'
import TrackingPanel from './TrackingPanel'

vi.mock('@/api/client', () => ({
  cancelTracking: vi.fn(), connectTracking: vi.fn(), disconnectTracking: vi.fn(), fetchTracking: vi.fn(), pollTracking: vi.fn(), updateTracking: vi.fn(),
}))

const trakt = (extra: Partial<TrackingService> = {}): TrackingService => ({
  id: 'trakt', name: 'Trakt', configured: true, keys: ['TRAKT_CLIENT_ID'], connected: false, enabled: false, needs_login: false, pending: 0, error: '', ...extra,
})
const services = (...list: TrackingService[]) => ({ ok: true, services: list })
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
const click = async (name: string) => { fireEvent.click(screen.getByRole('button', { name })); await wait(0) }
const show = async (...list: TrackingService[]) => {
  vi.mocked(fetchTracking).mockResolvedValue(services(...list))
  const view = render(<TrackingPanel backendReady />)
  await wait(0)
  return view
}

beforeEach(() => {
  vi.useFakeTimers()
  for (const mock of [cancelTracking, connectTracking, disconnectTracking, fetchTracking, pollTracking, updateTracking]) vi.mocked(mock).mockReset()
  vi.mocked(connectTracking).mockResolvedValue({ ok: true, user_code: 'AB12', verification_url: 'https://trakt.tv/activate', expires_in: 600, interval: 5 })
})
afterEach(() => vi.useRealTimers())

describe('TrackingPanel', () => {
  it('sem Client ID explica onde guardar e não oferece conectar', async () => {
    await show(trakt({ configured: false }))
    expect(screen.getByText('Sem Client ID')).toBeInTheDocument()
    expect(screen.getByText('TRAKT_CLIENT_ID')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Conectar Trakt' })).toBeNull()
  })

  it('mostra o código, espera no ritmo do servidor e conecta', async () => {
    await show(trakt())
    await click('Conectar Trakt')
    expect(screen.getByText('AB12')).toBeInTheDocument()
    expect(screen.getByRole('link')).toHaveAttribute('href', 'https://trakt.tv/activate')
    vi.mocked(pollTracking).mockResolvedValueOnce({ ok: true, status: 'pending', interval: 10 })
      .mockRejectedValueOnce(new Error('o serviço não respondeu a tempo'))
      .mockResolvedValueOnce({ ok: true, status: 'connected' })
    await wait(5_000)
    await wait(9_000)
    expect(pollTracking).toHaveBeenCalledTimes(1)
    await wait(1_000)
    expect(screen.getByRole('alert')).toHaveTextContent('a tempo')
    vi.mocked(fetchTracking).mockResolvedValue(services(trakt({ connected: true, enabled: true, pending: 2 })))
    await wait(10_000)
    expect(screen.getByText('Conectado')).toBeInTheDocument()
    expect(screen.getByText('2 eventos esperam o serviço responder.')).toBeInTheDocument()
    expect(screen.queryByText('AB12')).toBeNull()
    await wait(60_000)
    expect(pollTracking).toHaveBeenCalledTimes(3)
  })

  it('código vencido avisa; cancelar para de perguntar', async () => {
    await show(trakt())
    await click('Conectar Trakt')
    vi.mocked(pollTracking).mockResolvedValue({ ok: true, status: 'expired' })
    await wait(5_000)
    expect(screen.getByRole('alert')).toHaveTextContent('O código venceu')
    vi.mocked(cancelTracking).mockResolvedValue(services(trakt()))
    await click('Conectar Trakt')
    await click('Cancelar')
    await wait(60_000)
    expect(pollTracking).toHaveBeenCalledTimes(1)
    expect(cancelTracking).toHaveBeenCalledWith('trakt')
  })

  it('cancelar a reconexão não apaga a conta que já existe', async () => {
    const expired = trakt({ connected: true, enabled: true, needs_login: true, pending: 3 })
    await show(expired)
    await click('Conectar Trakt')
    vi.mocked(cancelTracking).mockResolvedValue(services(expired))
    await click('Cancelar')
    expect(disconnectTracking).not.toHaveBeenCalled()
    expect(screen.getByText('3 eventos esperam o serviço responder.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Conectar Trakt' })).toBeEnabled()
  })

  it('pausa, desconecta e mostra a conta que precisa entrar de novo', async () => {
    await show(trakt({ connected: true, enabled: true, needs_login: true, pending: 1, error: 'a autorização venceu' }))
    expect(screen.getByText('Precisa entrar de novo')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Conectar Trakt' })).toBeInTheDocument()
    expect(screen.getByText('1 evento espera o serviço responder.')).toBeInTheDocument()
    vi.mocked(updateTracking).mockResolvedValue(services(trakt({ connected: true })))
    fireEvent.click(screen.getByRole('checkbox'))
    await wait(0)
    expect(updateTracking).toHaveBeenCalledWith('trakt', false)
    expect(screen.getByText('Pausado')).toBeInTheDocument()
    vi.mocked(disconnectTracking).mockResolvedValue(services(trakt()))
    await click('Desconectar Trakt')
    expect(screen.getByText('Desconectado')).toBeInTheDocument()
  })

  it('mostra as falhas de consulta e de conexão', async () => {
    vi.mocked(fetchTracking).mockRejectedValue(new Error('HTTP 500'))
    const view = render(<TrackingPanel backendReady />)
    await wait(0)
    expect(screen.getByRole('alert')).toHaveTextContent('HTTP 500')
    view.unmount()
    await show(trakt())
    vi.mocked(connectTracking).mockRejectedValue('recusado')
    await click('Conectar Trakt')
    expect(screen.getByRole('alert')).toHaveTextContent('recusado')
  })
})
