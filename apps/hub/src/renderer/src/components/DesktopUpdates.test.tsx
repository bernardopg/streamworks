import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import type { UpdateState } from '../../../preload/updates'
import { DesktopUpdates } from './DesktopUpdates'

afterEach(() => {
  delete window.streamworksUpdates
})

it('não mostra controles de atualização na PWA', () => {
  expect(render(<DesktopUpdates />).container).toBeEmptyDOMElement()
})

it('oferece a página para pacotes e só instala o AppImage por ação explícita', async () => {
  const user = userEvent.setup()
  const state: UpdateState = { enabled: true, portable: false, phase: 'idle', version: '2.1.0' }
  const request = vi.fn().mockResolvedValue(state)
  const unsubscribe = vi.fn()
  let change: (state: UpdateState) => void
  window.streamworksUpdates = {
    request,
    subscribe: (cb) => {
      change = cb
      return unsubscribe
    },
  }
  const panel = render(<DesktopUpdates />)
  expect(await screen.findByText(/2.1.0 disponível/)).toBeVisible()
  expect(request.mock.calls).toEqual([['status']])
  await user.click(screen.getByText('Abrir página da versão'))
  expect(request).toHaveBeenLastCalledWith('release')
  act(() => change({ ...state, portable: true }))
  screen.getByText('Baixar e instalar').focus()
  await user.keyboard('{Enter}')
  expect(request).toHaveBeenLastCalledWith('install')
  act(() => change({ ...state, phase: 'installing' }))
  expect(screen.getByRole('switch')).toBeDisabled()
  act(() => change({ ...state, phase: 'restart' }))
  expect(screen.getByText(/Encerre o Hub/)).toBeVisible()
  act(() => change({ ...state, phase: 'error' }))
  expect(screen.getByText(/preservada/)).toBeVisible()
  request.mockResolvedValueOnce({ ...state, enabled: false, version: undefined })
  await user.click(screen.getByRole('switch'))
  expect(request).toHaveBeenLastCalledWith('disable')
  expect(screen.getByRole('switch')).not.toBeChecked()
  request.mockRejectedValueOnce(Error())
  await user.click(screen.getByRole('switch'))
  expect(request).toHaveBeenLastCalledWith('enable')
  expect(screen.getByText(/concluir a ação/)).toBeVisible()
  panel.unmount()
  expect(unsubscribe).toHaveBeenCalledOnce()
})
