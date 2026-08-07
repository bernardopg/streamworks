import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import EmptyState from './EmptyState'

describe('EmptyState', () => {
  it('renderiza título e mensagem', () => {
    render(<EmptyState title="Nada aqui" message="Você ainda não adicionou favoritos" />)
    expect(screen.getByText('Nada aqui')).toBeTruthy()
    expect(screen.getByText('Você ainda não adicionou favoritos')).toBeTruthy()
  })

  it('usa ícone padrão quando não fornecido', () => {
    const { container } = render(<EmptyState title="Vazio" message="msg" />)
    expect(container.querySelector('[aria-hidden]')?.textContent).toBe('◎')
  })

  it('usa ícone customizado', () => {
    const { container } = render(<EmptyState title="Vazio" message="msg" icon="★" />)
    expect(container.querySelector('[aria-hidden]')?.textContent).toBe('★')
  })

  it('não renderiza botão sem actionLabel e onAction', () => {
    render(<EmptyState title="Vazio" message="msg" />)
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('não renderiza botão com actionLabel mas sem onAction', () => {
    render(<EmptyState title="Vazio" message="msg" actionLabel="Adicionar" />)
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('renderiza botão e disputa callback', () => {
    const onAction = vi.fn()
    render(<EmptyState title="Vazio" message="msg" actionLabel="Recarregar" onAction={onAction} />)
    const btn = screen.getByRole('button', { name: 'Recarregar' })
    fireEvent.click(btn)
    expect(onAction).toHaveBeenCalledOnce()
  })
})
