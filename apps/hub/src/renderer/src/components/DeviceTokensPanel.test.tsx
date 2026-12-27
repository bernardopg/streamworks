import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createDevice, listDevices, revokeDevice } from '@/api/client'
import DeviceTokensPanel from './DeviceTokensPanel'

vi.mock('@/api/client', () => ({
  listDevices: vi.fn(),
  createDevice: vi.fn(),
  revokeDevice: vi.fn(),
}))

const active = {
  id: 'abcdef123456',
  label: 'TV da sala',
  scopes: ['catalog', 'preferences'],
  created_at: 1,
  last_used_at: null,
  revoked_at: null,
}

describe('DeviceTokensPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('lista aparelhos ativos e revogados', async () => {
    vi.mocked(listDevices).mockResolvedValue({
      ok: true,
      devices: [active, { ...active, id: 'b', label: 'Antigo', revoked_at: 2, last_used_at: 3 }],
    })
    render(<DeviceTokensPanel backendReady={true} />)
    expect(await screen.findByText('TV da sala')).toBeInTheDocument()
    expect(screen.getByText(/catálogo \+ favoritos e recentes · último uso nunca/)).toBeInTheDocument()
    expect(screen.getByText('Revogados: Antigo')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'outro' } })
    expect(screen.queryByText('TV da sala')).toBeNull()
  })

  it('emite token com o escopo de addons só quando o dono marca', async () => {
    vi.mocked(listDevices).mockResolvedValue({ ok: true, devices: [{ ...active, scopes: ['catalog', 'preferences', 'addons', 'novo'] }] })
    vi.mocked(createDevice).mockResolvedValue({ ok: true, device: active, token: 'swd_segredo' })
    render(<DeviceTokensPanel backendReady={true} />)
    expect(await screen.findByText(/catálogo \+ favoritos e recentes \+ gerir addons \+ novo/)).toBeInTheDocument()

    const box = screen.getByLabelText('Este aparelho pode instalar e remover addons')
    fireEvent.change(screen.getByLabelText('Nome do aparelho'), { target: { value: 'Celular' } })
    fireEvent.click(box)
    fireEvent.click(screen.getByRole('button', { name: 'Emitir token' }))
    await waitFor(() => expect(createDevice).toHaveBeenCalledWith('Celular', ['catalog', 'preferences', 'addons']))
    // A marca não fica para o próximo aparelho.
    await waitFor(() => expect(box).not.toBeChecked())
    fireEvent.change(screen.getByLabelText('Nome do aparelho'), { target: { value: 'TV' } })
    fireEvent.click(screen.getByRole('button', { name: 'Emitir token' }))
    await waitFor(() => expect(createDevice).toHaveBeenLastCalledWith('TV', undefined))
  })

  it('emite token uma vez, copia e permite fechar', async () => {
    vi.mocked(listDevices).mockResolvedValue({ ok: true, devices: [] })
    vi.mocked(createDevice).mockResolvedValue({ ok: true, device: active, token: 'swd_segredo' })
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    render(<DeviceTokensPanel backendReady={true} />)
    expect(await screen.findByText('Nenhum aparelho ativo.')).toBeInTheDocument()

    fireEvent.change(screen.getByPlaceholderText('Ex.: TV da sala'), { target: { value: ' Pixel ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Emitir token' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('swd_segredo')
    expect(alert).toHaveTextContent('https://<gateway>/catalog/addon/swd_segredo/manifest.json')
    expect(createDevice).toHaveBeenCalledWith('Pixel', undefined)
    fireEvent.click(screen.getByRole('button', { name: 'Copiar' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('swd_segredo'))
    expect(await screen.findByRole('button', { name: 'Copiado' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Fechar' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('mostra erro de cópia, de emissão e de listagem', async () => {
    vi.mocked(listDevices).mockRejectedValueOnce(new Error('token de controle ausente'))
    const { unmount } = render(<DeviceTokensPanel backendReady={true} />)
    expect(await screen.findByText('token de controle ausente')).toBeInTheDocument()
    unmount()

    vi.mocked(listDevices).mockResolvedValue({ ok: true, devices: [] })
    vi.mocked(createDevice).mockResolvedValueOnce({ ok: false, error: 'nome inválido' })
    render(<DeviceTokensPanel backendReady={true} />)
    fireEvent.change(await screen.findByPlaceholderText('Ex.: TV da sala'), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Emitir token' }))
    expect(await screen.findByText('nome inválido')).toBeInTheDocument()

    vi.mocked(createDevice).mockResolvedValueOnce({ ok: true, device: active, token: 'swd_t' })
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn().mockRejectedValue(new Error('negado')) },
      configurable: true,
    })
    fireEvent.change(screen.getByPlaceholderText('Ex.: TV da sala'), { target: { value: 'y' } })
    fireEvent.click(screen.getByRole('button', { name: 'Emitir token' }))
    await screen.findByRole('alert')
    fireEvent.click(screen.getByRole('button', { name: 'Copiar' }))
    expect(await screen.findByText(/copie manualmente/)).toBeInTheDocument()
  })

  it('revoga aparelho e recarrega a lista', async () => {
    vi.mocked(listDevices)
      .mockResolvedValueOnce({ ok: true, devices: [active] })
      .mockResolvedValueOnce({ ok: true, devices: [] })
    vi.mocked(revokeDevice).mockResolvedValue({ ok: true, revoked: true })
    render(<DeviceTokensPanel backendReady={true} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Revogar' }))
    await waitFor(() => expect(revokeDevice).toHaveBeenCalledWith('abcdef123456'))
    expect(await screen.findByText('Nenhum aparelho ativo.')).toBeInTheDocument()
  })

  it('mostra falha ao revogar e não carrega sem backend', async () => {
    vi.mocked(listDevices).mockResolvedValue({ ok: true, devices: [active] })
    vi.mocked(revokeDevice).mockRejectedValue(new Error('falhou'))
    const { unmount } = render(<DeviceTokensPanel backendReady={true} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Revogar' }))
    expect(await screen.findByText('falhou')).toBeInTheDocument()
    unmount()

    vi.mocked(listDevices).mockClear()
    render(<DeviceTokensPanel backendReady={false} />)
    expect(listDevices).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Emitir token' })).toBeDisabled()
  })
})
