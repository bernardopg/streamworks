import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { changeSecret, fetchDebridServices, testDebridKey } from '@/api/client'
import type { SecretInfo } from '@/api/client'
import DebridPanel from './DebridPanel'

vi.mock('@/api/client', () => ({ changeSecret: vi.fn(), fetchDebridServices: vi.fn(), testDebridKey: vi.fn() }))

const KEY = 'chave-sintetica'
const secret = (defined: boolean) => ({ ok: true as const, secret: { defined } as SecretInfo })
const serve = (defined: boolean) => vi.mocked(fetchDebridServices).mockResolvedValue({
  ok: true,
  services: [
    { id: 'torbox', name: 'TorBox', secret: 'TORBOX_API_KEY', defined, cache_check: true },
    { id: 'realdebrid', name: 'Real-Debrid', secret: 'REALDEBRID_API_KEY', defined: false, cache_check: false },
  ],
})

beforeEach(() => {
  vi.resetAllMocks()
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})

async function type(value: string) {
  const input = await screen.findByLabelText<HTMLInputElement>('Chave de API TorBox')
  expect(input.type).toBe('password')
  fireEvent.change(input, { target: { value } })
  fireEvent.submit(input.form!)
}

it('define a chave sem deixá-la na tela', async () => {
  serve(false)
  vi.mocked(changeSecret).mockResolvedValue(secret(true))
  const { container } = render(<DebridPanel backendReady />)
  fireEvent.click(await screen.findByRole('button', { name: 'Definir chave TorBox', hidden: true }))
  serve(true)
  await type(KEY)
  expect(await screen.findByText('Chave guardada. Teste para conferir a conta.')).toBeInTheDocument()
  expect(changeSecret).toHaveBeenCalledWith({ action: 'set', key: 'TORBOX_API_KEY', value: KEY })
  expect(screen.getByText('Contas debrid · 1 definida')).toBeInTheDocument()
  expect(screen.getAllByText(/Não informa o que está em cache/)).toHaveLength(1)
  expect(container.innerHTML).not.toContain(KEY)
})

it('a falha ao guardar não repete o que o servidor disse', async () => {
  serve(true)
  vi.mocked(changeSecret).mockRejectedValueOnce(new Error(`valor ${KEY} inválido`)).mockResolvedValueOnce({ ok: false, error: KEY })
  const { container } = render(<DebridPanel backendReady />)
  for (let turn = 0; turn < 2; turn++) {
    fireEvent.click(await screen.findByRole('button', { name: 'Trocar chave TorBox', hidden: true }))
    await type(KEY)
    expect(await screen.findByText('Não foi possível guardar a chave.')).toBeInTheDocument()
  }
  expect(container.innerHTML).not.toContain(KEY)
  fireEvent.click(screen.getByRole('button', { name: 'Trocar chave TorBox', hidden: true }))
  fireEvent.click(screen.getByRole('button', { name: 'Cancelar', hidden: true }))
  expect(screen.queryByLabelText('Chave de API TorBox')).not.toBeInTheDocument()
})

it('testa a conta e mostra a assinatura ou o motivo', async () => {
  serve(true)
  vi.mocked(testDebridKey)
    .mockResolvedValueOnce({ ok: true, name: 'TorBox', expires_at: Date.UTC(2032, 5, 6, 12) / 1000 })
    .mockResolvedValueOnce({ ok: true, name: 'TorBox', expires_at: 0 })
    .mockRejectedValueOnce(new Error('TorBox: a conta está sem assinatura ativa'))
    .mockRejectedValueOnce('sem rede')
  render(<DebridPanel backendReady />)
  const button = await screen.findByRole('button', { name: 'Testar chave TorBox', hidden: true })
  for (const text of ['Conta ativa. Assinatura até 06/06/2032.', 'Conta ativa.', 'TorBox: a conta está sem assinatura ativa', 'sem rede']) {
    fireEvent.click(button)
    expect(await screen.findByText(text)).toBeInTheDocument()
    await waitFor(() => expect(button).toBeEnabled())
  }
})

it('revogar pede confirmação e avisa quando o .env ainda vale', async () => {
  serve(true)
  render(<DebridPanel backendReady />)
  const button = await screen.findByRole('button', { name: 'Revogar chave TorBox', hidden: true })
  vi.mocked(window.confirm).mockReturnValueOnce(false)
  fireEvent.click(button)
  expect(changeSecret).not.toHaveBeenCalled()
  vi.mocked(changeSecret)
    .mockResolvedValueOnce(secret(true))
    .mockResolvedValueOnce(secret(false))
    .mockResolvedValueOnce({ ok: false, error: 'x' })
  for (const text of ['Chave do Hub revogada; vale a do .env do servidor.', 'Chave revogada neste servidor.', 'Não foi possível revogar a chave.']) {
    fireEvent.click(button)
    expect(await screen.findByText(text)).toBeInTheDocument()
    await waitFor(() => expect(button).toBeEnabled())
  }
})

it('sem servidor ou com servidor antigo, o cartão não aparece', async () => {
  const { container, rerender } = render(<DebridPanel backendReady={false} />)
  vi.mocked(fetchDebridServices).mockRejectedValue(new Error('404'))
  rerender(<DebridPanel backendReady />)
  await waitFor(() => expect(fetchDebridServices).toHaveBeenCalledTimes(1))
  expect(container).toBeEmptyDOMElement()
})
