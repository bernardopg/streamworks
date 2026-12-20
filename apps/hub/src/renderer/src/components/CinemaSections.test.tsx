import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import CinemaSections from './CinemaSections'
import type { CinemaSection } from '@/lib/cinemaSections'

const sections: CinemaSection[] = [
  { id: 'anime', label: 'Animes', description: 'Animação japonesa.', rows: 5, movies: 0, series: 69 },
  { id: 'novelinha', label: 'Novelinhas', description: 'Episódios curtos.', rows: 0, movies: 2100, series: 0 },
  { id: 'documentario', label: 'Documentários', description: 'Seção nova do servidor.', rows: 1, movies: 0, series: 0 },
]

describe('CinemaSections', () => {
  it('não aparece quando não há seção nenhuma', () => {
    const { container } = render(<CinemaSections sections={[]} value="" onChange={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('mostra "Tudo" e um cartão por seção, com o que cada uma tem', () => {
    render(<CinemaSections sections={sections} value="" onChange={vi.fn()} />)
    const nav = screen.getByRole('navigation', { name: 'Seções do Cinema' })
    expect(nav).toBeInTheDocument()
    expect(screen.getAllByRole('button').map(button => button.textContent)).toEqual([
      'TudoFilmes, séries e addons',
      'Animes69 títulos · 5 fileiras',
      'Novelinhas2,1\u00a0mil títulos',
      'Documentários1 fileira',
    ])
    // A descrição fica na dica do cartão; "Tudo" começa escolhido.
    expect(screen.getByRole('button', { name: /animes/i })).toHaveAttribute('title', 'Animação japonesa.')
    expect(screen.getByRole('button', { name: /tudo/i })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /animes/i })).toHaveAttribute('aria-pressed', 'false')
  })

  it('escolhe a seção, e tocar na escolhida ou em "Tudo" desfaz', () => {
    const onChange = vi.fn()
    const { rerender } = render(<CinemaSections sections={sections} value="" onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: /novelinhas/i }))
    expect(onChange).toHaveBeenLastCalledWith('novelinha')

    rerender(<CinemaSections sections={sections} value="novelinha" onChange={onChange} />)
    expect(screen.getByRole('button', { name: /novelinhas/i })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /tudo/i })).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(screen.getByRole('button', { name: /novelinhas/i }))
    expect(onChange).toHaveBeenLastCalledWith('')
    fireEvent.click(screen.getByRole('button', { name: /animes/i }))
    expect(onChange).toHaveBeenLastCalledWith('anime')
    fireEvent.click(screen.getByRole('button', { name: /tudo/i }))
    expect(onChange).toHaveBeenLastCalledWith('')
  })

  it('põe até quatro capas ao fundo do cartão e tira a que não carrega', () => {
    const covers = { anime: ['https://img.exemplo.invalid/1.jpg', 'https://img.exemplo.invalid/2.jpg', 'https://img.exemplo.invalid/3.jpg', 'https://img.exemplo.invalid/4.jpg', 'https://img.exemplo.invalid/5.jpg'], novelinha: [] }
    const { container } = render(<CinemaSections sections={sections} value="anime" onChange={vi.fn()} covers={covers} />)
    const images = [...container.querySelectorAll('img')]
    expect(images.map(image => image.getAttribute('src'))).toEqual(covers.anime.slice(0, 4))
    // Capa é enfeite: sem texto alternativo e sem mandar o endereço da página.
    expect(images.every(image => image.getAttribute('alt') === '' && image.getAttribute('referrerpolicy') === 'no-referrer')).toBe(true)

    fireEvent.error(images[1])
    expect([...container.querySelectorAll('img')].map(image => image.getAttribute('src'))).toEqual([covers.anime[0], covers.anime[2], covers.anime[3]])
  })
})
