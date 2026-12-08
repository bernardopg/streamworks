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
})
