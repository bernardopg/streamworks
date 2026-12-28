import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import AddonListForm from './AddonListForm'

function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
}

describe('AddonListForm', () => {
  it('envia a lista M3U sem espaços nas pontas e limpa os campos', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<AddonListForm disabled={false} busy={false} onSubmit={onSubmit} />)
    const add = screen.getByRole('button', { name: 'Adicionar' })
    expect(add).toBeDisabled()
    fill('Nome', '  Minha lista ')
    expect(add).toBeDisabled()
    fill('URL da lista', ' http://painel.exemplo.invalid/lista.m3u ')
    fireEvent.click(add)
    await waitFor(() => expect(screen.getByLabelText('Nome')).toHaveValue(''))
    expect(onSubmit).toHaveBeenCalledWith({ kind: 'm3u', name: 'Minha lista', url: 'http://painel.exemplo.invalid/lista.m3u' })
    expect(screen.getByLabelText('URL da lista')).toHaveValue('')
  })

  it('envia a conta Xtream com a senha como digitada e mantém os campos se o servidor recusa', async () => {
    const onSubmit = vi.fn().mockResolvedValue(false)
    render(<AddonListForm disabled={false} busy={false} onSubmit={onSubmit} />)
    fireEvent.click(screen.getByRole('radio', { name: 'Conta Xtream' }))
    expect(screen.getByRole('radio', { name: 'Conta Xtream' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.queryByLabelText('URL da lista')).not.toBeInTheDocument()
    fill('Nome', 'Conta')
    fill('Servidor', ' http://painel.exemplo.invalid:8080 ')
    fill('Usuário', ' u ')
    expect(screen.getByRole('button', { name: 'Adicionar' })).toBeDisabled()
    fill('Senha', ' com espaço ')
    expect(screen.getByLabelText('Senha')).toHaveAttribute('type', 'password')
    fireEvent.submit(screen.getByRole('form', { name: 'Adicionar lista ou conta' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({
      kind: 'xtream', name: 'Conta', server: 'http://painel.exemplo.invalid:8080', username: 'u', password: ' com espaço ',
    }))
    expect(screen.getByLabelText('Usuário')).toHaveValue(' u ')
  })

  it('não envia vazio, nem desabilitado, e avisa enquanto baixa', () => {
    const onSubmit = vi.fn()
    const { rerender } = render(<AddonListForm disabled={false} busy={false} onSubmit={onSubmit} />)
    fireEvent.submit(screen.getByRole('form', { name: 'Adicionar lista ou conta' }))
    expect(onSubmit).not.toHaveBeenCalled()
    fill('Nome', 'x')
    fill('URL da lista', 'http://painel.exemplo.invalid/l.m3u')
    rerender(<AddonListForm disabled={true} busy={false} onSubmit={onSubmit} />)
    expect(screen.getByRole('button', { name: 'Adicionar' })).toBeDisabled()
    rerender(<AddonListForm disabled={false} busy={true} onSubmit={onSubmit} />)
    expect(screen.getByRole('button', { name: 'Baixando…' })).toBeDisabled()
  })

  it('envia o arquivo da lista com o guia opcional e limpa a escolha', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<AddonListForm disabled={false} busy={false} onSubmit={onSubmit} />)
    fireEvent.click(screen.getByRole('radio', { name: 'Arquivo' }))
    expect(screen.getByText(/envie de novo/)).toBeInTheDocument()
    fill('Nome', 'Arquivo')
    expect(screen.getByRole('button', { name: 'Adicionar' })).toBeDisabled()
    const file = new File(['#EXTM3U'], 'lista.m3u', { type: 'audio/x-mpegurl' })
    fireEvent.change(screen.getByLabelText('Arquivo da lista'), { target: { files: [file] } })
    fill('Guia XMLTV (opcional)', ' https://guia.exemplo.invalid/epg.xml ')
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ kind: 'file', name: 'Arquivo', file, guide: 'https://guia.exemplo.invalid/epg.xml' }))
    await waitFor(() => expect(screen.getByLabelText('Guia XMLTV (opcional)')).toHaveValue(''))
  })

  it('envia o endereço do Saimo sem guia e sem os campos de conta', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<AddonListForm disabled={false} busy={false} onSubmit={onSubmit} />)
    fireEvent.click(screen.getByRole('radio', { name: 'Saimo' }))
    expect(screen.queryByLabelText('Guia XMLTV (opcional)')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('URL da lista')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Servidor')).not.toBeInTheDocument()
    expect(screen.getByText(/fontes alternativas de cada título/)).toBeInTheDocument()
    fill('Nome', ' Saimo canais ')
    expect(screen.getByRole('button', { name: 'Adicionar' })).toBeDisabled()
    fill('Endereço do Saimo', ' https://lista.exemplo.invalid/ ')
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }))
    await waitFor(() => expect(screen.getByLabelText('Endereço do Saimo')).toHaveValue(''))
    expect(onSubmit).toHaveBeenCalledWith({ kind: 'saimo', name: 'Saimo canais', url: 'https://lista.exemplo.invalid/' })
  })

  it('Pluto TV só pede o nome e envia o provedor', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<AddonListForm disabled={false} busy={false} onSubmit={onSubmit} />)
    fireEvent.click(screen.getByRole('radio', { name: 'Pluto TV' }))
    for (const label of ['URL da lista', 'Endereço do Saimo', 'Servidor', 'Guia XMLTV (opcional)']) expect(screen.queryByLabelText(label)).not.toBeInTheDocument()
    expect(screen.getByText(/direto da origem/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar' })).toBeDisabled()
    fill('Nome', ' Pluto TV ')
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ kind: 'fast', name: 'Pluto TV', provider: 'pluto' }))
  })

  it('envia o portal Stalker com o aviso de experimental e limpa as credenciais', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<AddonListForm disabled={false} busy={false} onSubmit={onSubmit} />)
    expect(screen.queryByRole('note')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: 'Portal Stalker' }))
    expect(screen.getByRole('note')).toHaveTextContent(/Recurso experimental.*O portal entra desligado/)
    for (const label of ['URL da lista', 'Servidor', 'Guia XMLTV (opcional)']) expect(screen.queryByLabelText(label)).not.toBeInTheDocument()
    fill('Nome', ' Portal ')
    fill('Endereço do portal', ' http://portal.exemplo.invalid/c/ ')
    expect(screen.getByRole('button', { name: 'Adicionar' })).toBeDisabled()
    fill('MAC do aparelho', ' 00:1a:79:ab:cd:ef ')
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }))
    await waitFor(() => expect(screen.getByLabelText('MAC do aparelho')).toHaveValue(''))
    expect(screen.getByLabelText('Endereço do portal')).toHaveValue('')
    expect(onSubmit).toHaveBeenCalledWith({ kind: 'stalker', name: 'Portal', portal: 'http://portal.exemplo.invalid/c/', mac: '00:1a:79:ab:cd:ef' })
  })

  it('o envio de arquivo aceita os formatos que o servidor lê', () => {
    render(<AddonListForm disabled={false} busy={false} onSubmit={vi.fn()} />)
    fireEvent.click(screen.getByRole('radio', { name: 'Arquivo' }))
    const accept = screen.getByLabelText('Arquivo da lista').getAttribute('accept') ?? ''
    for (const extension of ['.m3u', '.gz', '.xspf', '.pls', '.json']) expect(accept.split(',')).toContain(extension)
    expect(screen.getByText(/XSPF, PLS e JSON/)).toBeInTheDocument()
  })

  it('conta Xtream não pede guia: vem do painel', () => {
    render(<AddonListForm disabled={false} busy={true} onSubmit={vi.fn()} />)
    fireEvent.click(screen.getByRole('radio', { name: 'Conta Xtream' }))
    expect(screen.queryByLabelText('Guia XMLTV (opcional)')).not.toBeInTheDocument()
    expect(screen.getByText(/programas anteriores/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: 'Arquivo' }))
    expect(screen.getByRole('button', { name: 'Enviando…' })).toBeDisabled()
  })
})
