import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import FilterDropdown from './FilterDropdown'

const options = Array.from({ length: 12 }, (_, index) => ({
  value: `c${index}`,
  label: index === 7 ? 'Ucrânia' : `País ${index}`,
  count: index + 1,
}))

describe('FilterDropdown', () => {
  it('lista todas as opções, busca e seleciona', () => {
    const onChange = vi.fn()
    render(<FilterDropdown label="País" options={options} value="" onChange={onChange} />)

    fireEvent.click(screen.getByRole('button', { name: /país/i }))
    expect(screen.getAllByRole('option')).toHaveLength(13)
    fireEvent.change(screen.getByRole('textbox', { name: /buscar país/i }), { target: { value: 'ucr' } })
    expect(screen.getAllByRole('option')).toHaveLength(2)
    fireEvent.click(screen.getByRole('option', { name: /ucrânia/i }).querySelector('button')!)
    expect(onChange).toHaveBeenCalledWith('c7')
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('mostra a seleção, limpa pelo X e fecha com Escape', () => {
    const onChange = vi.fn()
    render(<FilterDropdown label="Modalidade" options={options.slice(0, 3)} value="c1" onChange={onChange} allLabel="Todas" />)

    const trigger = screen.getByRole('button', { name: /^modalidade/i })
    expect(trigger).toHaveTextContent('País 1')
    fireEvent.click(screen.getByRole('button', { name: /limpar filtro modalidade/i }))
    expect(onChange).toHaveBeenCalledWith('')

    fireEvent.click(trigger)
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('só conta "todos" quando recebe a contagem exata', () => {
    const { unmount } = render(<FilterDropdown label="País" options={options.slice(0, 3)} value="" onChange={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: /país/i }))
    expect(screen.getByRole('option', { name: /todos/i })).toHaveTextContent(/^Todos$/)
    unmount()
    render(<FilterDropdown label="País" options={options.slice(0, 3)} value="" onChange={vi.fn()} allCount={5} />)
    fireEvent.click(screen.getByRole('button', { name: /país/i }))
    expect(screen.getByRole('option', { name: /todos/i })).toHaveTextContent('Todos5')
  })

  it('fecha ao clicar fora e avisa quando a busca não acha nada', () => {
    render(<FilterDropdown label="País" options={options} value="" onChange={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: /país/i }))
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'zzz' } })
    expect(screen.getByText('Nada encontrado')).toBeInTheDocument()
    fireEvent.mouseDown(document.body)
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })
})
