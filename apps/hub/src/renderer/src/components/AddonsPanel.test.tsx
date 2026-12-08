import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddons, installAddon, refreshAddon, removeAddon, updateAddon } from '@/api/client'
import type { AddonRecord } from '@/api/client'
import AddonsPanel from './AddonsPanel'

vi.mock('@/api/client', () => ({
  fetchAddons: vi.fn(),
  installAddon: vi.fn(),
  updateAddon: vi.fn(),
  removeAddon: vi.fn(),
  refreshAddon: vi.fn(),
}))

const addon: AddonRecord = {
  id: 'org.exemplo.um',
  name: 'Addon Um',
  description: '<b>Catálogo</b> de teste',
  version: '1.0.0',
  logo: '',
  types: ['movie'],
  resources: ['catalog', 'stream', 'outro'],
  catalogs: 2,
  adult: false,
  p2p: false,
  configurable: false,
  position: 0,
  enabled: true,
  adult_allowed: false,
  health: 'ok',
  failures: 0,
  last_error_message: '',
}

const second: AddonRecord = {
  ...addon,
  id: 'org.exemplo.dois',
  name: 'Addon Dois',
  description: '',
  logo: 'https://addon.exemplo.invalid/logo.png',
  catalogs: 1,
  adult: true,
  p2p: true,
  position: 1,
  health: 'paused',
  failures: 5,
  last_error_message: 'o addon não respondeu a tempo',
}

function listed(...addons: AddonRecord[]) {
  vi.mocked(fetchAddons).mockResolvedValue({ ok: true, addons, limits: { addons: 32 } })
}

describe('AddonsPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('mostra o estado vazio e o aviso de responsabilidade', async () => {
    listed()
    render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByText('Nenhum addon instalado')).toBeInTheDocument()
    expect(screen.getByText(/não distribui nem recomenda addons/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Instalar' })).toBeDisabled()
  })

  it('não consulta o servidor antes de o backend ficar pronto', () => {
    render(<AddonsPanel backendReady={false} />)
    expect(fetchAddons).not.toHaveBeenCalled()
  })

  it('lista addons com saúde, selos e texto do addon sem interpretar HTML', async () => {
    listed(addon, second)
    render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByText('Addon Um')).toBeInTheDocument()
    expect(screen.getByText('<b>Catálogo</b> de teste')).toBeInTheDocument()
    expect(screen.getByText('catálogo · streams · outro · 2 fileiras')).toBeInTheDocument()
    expect(screen.getByText('Respondendo')).toBeInTheDocument()
    expect(screen.getByText('Em pausa')).toBeInTheDocument()
    expect(screen.getByText('P2P')).toBeInTheDocument()
    expect(screen.getByText('Última falha: o addon não respondeu a tempo.')).toBeInTheDocument()
    expect(screen.getByText('Oculto até você liberar conteúdo adulto.')).toBeInTheDocument()
    expect(screen.getByText(/2 de 32 addons/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Subir Addon Um' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Descer Addon Dois' })).toBeDisabled()
  })

  it('instala por URL e limpa o campo', async () => {
    listed()
    vi.mocked(installAddon).mockResolvedValue({ ok: true, addon })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Nenhum addon instalado')
    const input = screen.getByLabelText('URL do addon')
    fireEvent.change(input, { target: { value: '  https://addon.exemplo.invalid/manifest.json ' } })
    listed(addon)
    fireEvent.click(screen.getByRole('button', { name: 'Instalar' }))
    expect(await screen.findByText('Addon instalado.')).toBeInTheDocument()
    expect(installAddon).toHaveBeenCalledWith('https://addon.exemplo.invalid/manifest.json')
    expect(input).toHaveValue('')
    expect(screen.getByText('Addon Um')).toBeInTheDocument()
  })

  it('mostra a recusa do servidor e mantém a URL digitada', async () => {
    listed()
    vi.mocked(installAddon).mockResolvedValue({ ok: false, error: 'manifesto com id inválido' })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Nenhum addon instalado')
    const input = screen.getByLabelText('URL do addon')
    fireEvent.change(input, { target: { value: 'https://x.invalid' } })
    fireEvent.submit(input.closest('form')!)
    expect(await screen.findByRole('alert')).toHaveTextContent('manifesto com id inválido')
    expect(input).toHaveValue('https://x.invalid')

    vi.mocked(installAddon).mockResolvedValue({ ok: false })
    fireEvent.submit(input.closest('form')!)
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('O servidor recusou o pedido'))
  })

  it('ordena, habilita, libera adulto, atualiza e remove', async () => {
    listed(addon, second)
    vi.mocked(updateAddon).mockResolvedValue({ ok: true })
    vi.mocked(refreshAddon).mockResolvedValue({ ok: true })
    vi.mocked(removeAddon).mockResolvedValue({ ok: true })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Addon Dois')

    fireEvent.click(screen.getByRole('button', { name: 'Descer Addon Um' }))
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith('org.exemplo.um', { position: 1 }))
    fireEvent.click(await screen.findByRole('button', { name: 'Subir Addon Dois' }))
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith('org.exemplo.dois', { position: 0 }))
    await waitFor(() => expect(screen.getAllByLabelText('Habilitado')[0]).toBeEnabled())
    fireEvent.click(screen.getAllByLabelText('Habilitado')[0])
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith('org.exemplo.um', { enabled: false }))
    await waitFor(() => expect(screen.getByLabelText('Liberar conteúdo adulto')).toBeEnabled())
    fireEvent.click(screen.getByLabelText('Liberar conteúdo adulto'))
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith('org.exemplo.dois', { adult_allowed: true }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Atualizar Addon Um' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'Atualizar Addon Um' }))
    expect(await screen.findByText('Manifesto atualizado.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Remover Addon Dois' }))
    expect(await screen.findByText('Addon removido.')).toBeInTheDocument()
    expect(removeAddon).toHaveBeenCalledWith('org.exemplo.dois')
  })

  it('mostra falha de rede ao listar e ao agir', async () => {
    vi.mocked(fetchAddons).mockRejectedValueOnce(new Error('HTTP 500'))
    const { unmount } = render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 500')
    unmount()

    listed(addon)
    vi.mocked(removeAddon).mockRejectedValue('sem rede')
    render(<AddonsPanel backendReady={true} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Remover Addon Um' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('sem rede')
  })
})
