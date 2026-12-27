import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import TrackMenu from './TrackMenu'

const media = vi.hoisted(() => ({ sheet: false }))
vi.mock('@/lib/media', () => ({ useMediaQuery: () => media.sheet }))

afterEach(() => { media.sheet = false })

const show = (onClose = vi.fn()) => ({
  onClose,
  ...render(<TrackMenu label="Legendas" onClose={onClose}><button>Português</button></TrackMenu>),
})

it('abre acima do botão onde há espaço', () => {
  const { container } = show()
  expect(container).toContainElement(screen.getByRole('menu', { name: 'Legendas' }))
})

it('no celular em pé vira folha fora do vídeo e fecha ao tocar fora', () => {
  media.sheet = true
  const { container, onClose } = show()
  const menu = screen.getByRole('menu', { name: 'Legendas' })
  expect(container).not.toContainElement(menu)
  fireEvent.click(screen.getByRole('button', { name: 'Português' }))
  expect(onClose).not.toHaveBeenCalled()
  fireEvent.click(menu.parentElement!)
  expect(onClose).toHaveBeenCalledOnce()
})
