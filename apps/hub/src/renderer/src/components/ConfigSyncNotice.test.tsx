import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getConfigSync } from '@/api/client'
import ConfigSyncNotice from './ConfigSyncNotice'

vi.mock('@/api/client', () => ({ getConfigSync: vi.fn() }))

const idle = { ok: true, enabled: true, pending: 0, rejected: [] }

describe('ConfigSyncNotice', () => {
  beforeEach(() => { vi.useFakeTimers(); vi.resetAllMocks() })
  afterEach(() => { vi.useRealTimers() })
  const settle = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms))

  it('avisa enquanto a alteração viaja e some quando ela chega', async () => {
    vi.mocked(getConfigSync)
      .mockResolvedValueOnce({ ...idle, pending: 2 })
      .mockResolvedValueOnce({ ...idle, pending: 1 })
      .mockResolvedValue(idle)
    const { container } = render(<ConfigSyncNotice backendReady />)
    await settle()
    expect(screen.getByRole('status')).toHaveTextContent('2 alterações a caminho')
    await settle(15_000)
    expect(screen.getByRole('status')).toHaveTextContent('1 alteração a caminho')
    await settle(15_000)
    expect(container).toBeEmptyDOMElement()
  })

  it('mostra o que foi recusado, com o motivo', async () => {
    vi.mocked(getConfigSync).mockResolvedValue({
      ...idle,
      rejected: [
        { at: '2026-12-27T10:00:00+00:00', kind: 'sources', id: 'fonte-a', error: 'item não encontrado: fonte-a' },
        { at: '', kind: 'novo-tipo', id: '', error: 'operação desconhecida' },
      ],
    })
    render(<ConfigSyncNotice backendReady />)
    await settle()
    expect(screen.getByRole('alert')).toHaveTextContent('Fontes · fonte-a: item não encontrado: fonte-a')
    expect(screen.getByRole('alert')).toHaveTextContent('novo-tipo: operação desconhecida')
  })

  it('não aparece nem insiste em instalação de uma máquina ou servidor antigo', async () => {
    vi.mocked(getConfigSync).mockResolvedValueOnce({ ...idle, enabled: false })
    const { container, unmount } = render(<ConfigSyncNotice backendReady />)
    await settle(60_000)
    expect(container).toBeEmptyDOMElement()
    expect(getConfigSync).toHaveBeenCalledTimes(1)
    unmount()

    vi.mocked(getConfigSync).mockRejectedValue(new Error('HTTP 404'))
    const old = render(<ConfigSyncNotice backendReady />)
    await settle(60_000)
    expect(old.container).toBeEmptyDOMElement()
    expect(getConfigSync).toHaveBeenCalledTimes(2)
    old.unmount()

    render(<ConfigSyncNotice backendReady={false} />)
    await settle(60_000)
    expect(getConfigSync).toHaveBeenCalledTimes(2)
  })
})
