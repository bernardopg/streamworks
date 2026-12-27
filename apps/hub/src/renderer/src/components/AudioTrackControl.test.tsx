import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { audioOptions, preferredAudio, type AudioMenu } from '@/lib/audioTracks'
import AudioTrackControl from './AudioTrackControl'

const options = audioOptions([{ lang: 'por' }, { lang: 'eng' }])
const button = () => screen.getByRole('button', { name: 'Faixa de áudio' })

beforeEach(() => window.localStorage.clear())

it('some sem faixas ou com uma só', () => {
  const { container, rerender } = render(<AudioTrackControl menu={null} />)
  expect(container).toBeEmptyDOMElement()
  rerender(<AudioTrackControl menu={{ options: options.slice(0, 1), current: 0, pick: vi.fn() }} />)
  expect(container).toBeEmptyDOMElement()
})

it('marca a faixa atual, troca e guarda a escolha para o próximo título', () => {
  const pick = vi.fn()
  render(<AudioTrackControl menu={{ options, current: 0, pick }} />)
  fireEvent.click(button())
  expect(screen.getByRole('menuitemradio', { name: 'Português' })).toHaveAttribute('aria-checked', 'true')
  fireEvent.click(screen.getByRole('menuitemradio', { name: 'Inglês' }))
  expect(pick).toHaveBeenCalledWith(1)
  expect(preferredAudio(options)).toBe(1)
  expect(screen.queryByRole('menu')).toBeNull()
})

it('consulta o arquivo só ao abrir e diz o que achou', async () => {
  let answer: (found: boolean) => void = () => {}
  const load = vi.fn(() => new Promise<boolean>(done => { answer = done }))
  const menu: AudioMenu = { options: null, current: 0, pick: vi.fn(), load }
  const { container, rerender } = render(<AudioTrackControl menu={menu} />)
  expect(load).not.toHaveBeenCalled()
  fireEvent.click(button())
  expect(screen.getByRole('status')).toHaveTextContent('Procurando')
  answer(false)
  expect(await screen.findByText('A fonte não informou as faixas de áudio.')).toBeInTheDocument()

  // Uma falha não é definitiva: abrir de novo pergunta de novo.
  fireEvent.click(button())
  fireEvent.click(button())
  expect(load).toHaveBeenCalledTimes(2)
  rerender(<AudioTrackControl menu={{ options: options.slice(0, 1), current: 0, pick: vi.fn() }} />)
  expect(screen.getByRole('status')).toHaveTextContent('Só há uma faixa de áudio.')
  fireEvent.click(button())
  expect(container).toBeEmptyDOMElement()
})
