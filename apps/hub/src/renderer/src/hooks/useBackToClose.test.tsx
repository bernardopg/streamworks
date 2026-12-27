import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useBackToClose } from './useBackToClose'

const layer = () => (window.history.state as { layer?: number } | null)?.layer ?? 0
const layerIs = (value: number) => waitFor(() => expect(layer()).toBe(value))

beforeEach(async () => {
  await layerIs(0)
  window.history.pushState(null, '', '#/live')
})
afterEach(() => vi.restoreAllMocks())

const mount = (onClose = vi.fn(), open = true) => ({
  onClose,
  ...renderHook((props: { open: boolean }) => useBackToClose(props.open, onClose), { initialProps: { open } }),
})

it('voltar fecha a camada e mantém a página', async () => {
  const { onClose, unmount } = mount()
  await layerIs(1)
  act(() => window.history.back())
  await waitFor(() => expect(onClose).toHaveBeenCalledOnce())
  expect(window.location.hash).toBe('#/live')
  unmount()
  await layerIs(0)
})

it('fechar pelo botão devolve a entrada do histórico', async () => {
  const { onClose, rerender } = mount()
  await layerIs(1)
  rerender({ open: false })
  await layerIs(0)
  expect(onClose).not.toHaveBeenCalled()
  expect(window.location.hash).toBe('#/live')
})

it('voltar fecha só a camada de cima', async () => {
  const below = mount()
  const above = mount()
  await layerIs(2)
  act(() => window.history.back())
  await waitFor(() => expect(above.onClose).toHaveBeenCalledOnce())
  expect(below.onClose).not.toHaveBeenCalled()
  above.unmount()
  below.unmount()
  await layerIs(0)
})

it('trocar a busca pelo player usa uma entrada só', async () => {
  const push = vi.spyOn(window.history, 'pushState')
  const search = mount()
  await layerIs(1)
  const player = mount()
  search.unmount()
  await layerIs(1)
  expect(push).toHaveBeenCalledOnce()
  act(() => window.history.back())
  await waitFor(() => expect(player.onClose).toHaveBeenCalledOnce())
  player.unmount()
})

it('navegar por cima de uma camada não deixa entrada morta no voltar', async () => {
  const search = mount()
  await layerIs(1)
  act(() => window.history.pushState(null, '', '#/cinema'))
  search.unmount()
  act(() => window.history.back())
  await waitFor(() => expect(window.location.hash).toBe('#/live'))
  await layerIs(0)
  expect(search.onClose).not.toHaveBeenCalled()
})

it('camada que não abriu não mexe no histórico', async () => {
  const push = vi.spyOn(window.history, 'pushState')
  mount(vi.fn(), false).unmount()
  await Promise.resolve()
  expect(push).not.toHaveBeenCalled()
})
