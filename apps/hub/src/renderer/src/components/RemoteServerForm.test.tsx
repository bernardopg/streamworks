import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cancelPlexLogin, fetchPlexLogin, startPlexLogin, testRemoteServer } from '@/api/client'
import RemoteServerForm from './RemoteServerForm'

vi.mock('@/api/client', () => ({
  startPlexLogin: vi.fn(),
  fetchPlexLogin: vi.fn(),
  cancelPlexLogin: vi.fn(),
  testRemoteServer: vi.fn(),
}))

const LOGIN = { flow: 'f1', code: 'AB12', link: 'https://plex.tv/link', expires_in: 900, poll_seconds: 3 }
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }))

function open(props: Partial<Parameters<typeof RemoteServerForm>[0]> = {}) {
  const onSubmit = vi.fn().mockResolvedValue(true)
  const onClose = vi.fn()
  const view = render(<RemoteServerForm disabled={false} busy={false} onSubmit={onSubmit} onClose={onClose} {...props} />)
  return { onSubmit, onClose, ...view }
}

describe('RemoteServerForm', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(cancelPlexLogin).mockResolvedValue(undefined)
  })
  afterEach(() => vi.useRealTimers())

  it('conecta um Jellyfin com usuário e senha, depois de testar', async () => {
    vi.mocked(testRemoteServer).mockResolvedValueOnce({ ok: true, server: { product: 'Jellyfin', version: '12.4.0', libraries: ['Filmes', 'Séries'] } })
    const { onSubmit, onClose } = open()
    expect(screen.getByRole('button', { name: 'Conectar' })).toBeDisabled()
    type('Nome do servidor', ' Casa ')
    type('Endereço do servidor', 'https://jf.exemplo.invalid')
    type('Usuário do servidor', 'ana')
    type('Senha do servidor', 'segredo')
    const input = { kind: 'jellyfin', name: 'Casa', url: 'https://jf.exemplo.invalid', username: 'ana', password: 'segredo' }
    press('Testar')
    expect(await screen.findByText('Jellyfin 12.4.0 respondeu: Filmes, Séries.')).toBeInTheDocument()
    expect(testRemoteServer).toHaveBeenCalledWith(input)
    vi.mocked(testRemoteServer).mockRejectedValueOnce(new Error('o servidor recusou a credencial'))
    press('Testar')
    expect(await screen.findByRole('alert')).toHaveTextContent('recusou a credencial')
    press('Conectar')
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(onSubmit).toHaveBeenCalledWith({ username: 'ana', password: 'segredo' }, input)
  })

  it('aceita chave de API com e sem usuário, e fica aberto quando o servidor recusa', async () => {
    const { onSubmit, onClose } = open()
    onSubmit.mockResolvedValue(false)
    type('Nome do servidor', 'Casa')
    type('Endereço do servidor', 'https://jf.exemplo.invalid')
    type('Entrar com', 'key')
    expect(screen.getByRole('button', { name: 'Conectar' })).toBeDisabled()
    type('Chave', 'chave-sintetica')
    press('Conectar')
    await waitFor(() => expect(onSubmit).toHaveBeenLastCalledWith({ api_key: 'chave-sintetica' }, expect.anything()))
    type('Usuário da chave', 'ana')
    press('Conectar')
    await waitFor(() => expect(onSubmit).toHaveBeenLastCalledWith({ api_key: 'chave-sintetica', username: 'ana' }, expect.anything()))
    expect(onClose).not.toHaveBeenCalled()
  })

  it('WebDAV vale com token, com senha ou aberto', async () => {
    vi.mocked(testRemoteServer).mockResolvedValue({ ok: true, server: { product: 'WebDAV', version: '', libraries: [] } })
    const { onSubmit } = open()
    fireEvent.click(screen.getByRole('radio', { name: 'WebDAV' }))
    type('Nome do servidor', 'NAS')
    type('Endereço do servidor', 'https://nuvem.exemplo.invalid/dav')
    press('Testar')
    expect(await screen.findByText('WebDAV respondeu.')).toBeInTheDocument()
    type('Entrar com', 'key')
    expect(screen.queryByLabelText('Usuário da chave')).not.toBeInTheDocument()
    type('Token de acesso', 'token-sintetico')
    press('Conectar')
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ token: 'token-sintetico' }, expect.objectContaining({ kind: 'webdav' })))
  })

  it('entra no Plex pelo código e escolhe o servidor', async () => {
    vi.useFakeTimers()
    vi.mocked(startPlexLogin).mockResolvedValue(LOGIN)
    vi.mocked(fetchPlexLogin)
      .mockRejectedValueOnce(new Error('rede'))
      .mockResolvedValueOnce({ status: 'waiting', servers: [] })
      .mockResolvedValue({ status: 'authorized', servers: [{ id: 'm1', name: 'Casa', owned: true }, { id: 'm2', name: 'Bia', owned: false }] })
    const { onSubmit, unmount } = open()
    fireEvent.click(screen.getByRole('radio', { name: 'Plex' }))
    expect(screen.queryByLabelText('Endereço do servidor')).not.toBeInTheDocument()
    type('Nome do servidor', 'Plex de casa')
    await act(async () => press('Gerar código do Plex'))
    expect(screen.getByText('AB12')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Abrir plex.tv/link' })).toHaveAttribute('href', LOGIN.link)
    for (let turn = 0; turn < 3; turn += 1) await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(fetchPlexLogin).toHaveBeenCalledTimes(3)
    type('Servidor da conta', 'm2')
    expect(screen.getByRole('option', { name: 'Bia (compartilhado)' })).toBeInTheDocument()
    await act(async () => press('Conectar'))
    expect(onSubmit).toHaveBeenCalledWith({ flow: 'f1', server: 'm2' }, { kind: 'plex', name: 'Plex de casa', flow: 'f1', server: 'm2' })
    unmount()
    // Login usado: não há código para cancelar.
    expect(cancelPlexLogin).not.toHaveBeenCalled()
  })

  it('o código do Plex vence, pode ser cancelado e some ao fechar', async () => {
    vi.useFakeTimers()
    vi.mocked(startPlexLogin).mockResolvedValue(LOGIN)
    vi.mocked(fetchPlexLogin).mockResolvedValueOnce({ status: 'expired', servers: [] })
    vi.mocked(cancelPlexLogin).mockRejectedValue(new Error('rede'))
    const { unmount } = open()
    fireEvent.click(screen.getByRole('radio', { name: 'Plex' }))
    await act(async () => press('Gerar código do Plex'))
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(screen.getByText(/O código venceu/)).toBeInTheDocument()
    await act(async () => press('Gerar outro código'))
    await act(async () => press('Cancelar código'))
    expect(screen.queryByText('AB12')).not.toBeInTheDocument()
    vi.mocked(cancelPlexLogin).mockClear()
    await act(async () => press('Gerar código do Plex'))
    unmount()
    expect(cancelPlexLogin).toHaveBeenCalledWith('f1')
  })

  it('diz quando o Plex não gera o código e quando a conta não tem servidor', async () => {
    vi.useFakeTimers()
    vi.mocked(startPlexLogin).mockRejectedValueOnce(new Error('sem rede')).mockResolvedValue(LOGIN)
    vi.mocked(fetchPlexLogin).mockResolvedValue({ status: 'authorized', servers: [] })
    open({ known: { kind: 'plex', name: 'Casa' } })
    await act(async () => press('Gerar código do Plex'))
    expect(screen.getByRole('alert')).toHaveTextContent('sem rede')
    await act(async () => press('Gerar código do Plex'))
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(screen.getByText('Esta conta do Plex não tem servidor.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Entrar' })).toBeDisabled()
  })

  it('entrar de novo pede só a credencial', async () => {
    const { onSubmit, onClose } = open({ known: { kind: 'jellyfin', name: 'Casa' } })
    expect(screen.getByRole('form', { name: 'Entrar de novo em Casa' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Endereço do servidor')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Testar' })).not.toBeInTheDocument()
    type('Usuário do servidor', 'ana')
    press('Entrar')
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ username: 'ana', password: '' }, expect.anything()))
    onClose.mockClear()
    press('Fechar')
    expect(onClose).toHaveBeenCalled()
  })
})
