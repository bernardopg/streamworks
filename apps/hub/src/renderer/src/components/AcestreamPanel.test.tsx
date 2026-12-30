import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { changeSecret, fetchAcestreamEngine, testAcestreamEngine } from '@/api/client'
import type { SecretInfo } from '@/api/client'
import AcestreamPanel from './AcestreamPanel'

vi.mock('@/api/client', () => ({ changeSecret: vi.fn(), fetchAcestreamEngine: vi.fn(), testAcestreamEngine: vi.fn() }))

const ADDRESS = 'http://motor.example.test:6878'
const secret = (defined: boolean) => ({ ok: true as const, secret: { defined } as SecretInfo })
const serve = (defined: boolean) => vi.mocked(fetchAcestreamEngine).mockResolvedValue({
  ok: true, secret: 'ACESTREAM_ENGINE_URL', defined, sessions: 0, limit: 2, notice: 'P2P: o IP fica visível',
})
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name, hidden: true }))

beforeEach(() => {
  vi.resetAllMocks()
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})

async function save() {
  const input = await screen.findByLabelText<HTMLInputElement>('Endereço do motor AceStream')
  fireEvent.change(input, { target: { value: ADDRESS } })
  fireEvent.submit(input.form!)
}

it('define o motor com o aviso de P2P e sem deixar o endereço na tela', async () => {
  serve(false)
  vi.mocked(changeSecret).mockResolvedValue(secret(true))
  const { container } = render(<AcestreamPanel backendReady />)
  expect(await screen.findByText('P2P: o IP fica visível.')).toBeInTheDocument()
  await click('Definir motor')
  serve(true)
  await save()
  expect(await screen.findByText('Endereço guardado. Teste para conferir o motor.')).toBeInTheDocument()
  expect(changeSecret).toHaveBeenCalledWith({ action: 'set', key: 'ACESTREAM_ENGINE_URL', value: ADDRESS })
  expect(screen.getByText('Motor AceStream · definido')).toBeInTheDocument()
  expect(container.innerHTML).not.toContain('motor.example.test')
})

it('testa o motor e mostra a versão ou o motivo', async () => {
  serve(true)
  vi.mocked(testAcestreamEngine)
    .mockResolvedValueOnce({ ok: true, version: '3.2.3' })
    .mockResolvedValueOnce({ ok: true, version: '' })
    .mockRejectedValueOnce(new Error('o motor AceStream não respondeu'))
    .mockRejectedValueOnce('sem rede')
  render(<AcestreamPanel backendReady />)
  for (const text of ['Motor respondeu (versão 3.2.3).', 'Motor respondeu.', 'o motor AceStream não respondeu', 'sem rede']) {
    await click('Testar motor')
    expect(await screen.findByText(text)).toBeInTheDocument()
  }
})

it('remove o motor, só depois de confirmar', async () => {
  serve(true)
  vi.mocked(window.confirm).mockReturnValueOnce(false)
  vi.mocked(changeSecret).mockResolvedValueOnce(secret(true)).mockResolvedValueOnce(secret(false))
  render(<AcestreamPanel backendReady />)
  await click('Remover motor')
  expect(changeSecret).not.toHaveBeenCalled()
  await click('Remover motor')
  expect(await screen.findByText('Motor do Hub removido; vale o do .env do servidor.')).toBeInTheDocument()
  serve(false)
  await click('Remover motor')
  expect(await screen.findByText('Motor removido deste servidor.')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Testar motor', hidden: true })).not.toBeInTheDocument()
})

it('falha ao guardar não repete o que o servidor disse, e dá para desistir', async () => {
  serve(true)
  vi.mocked(changeSecret).mockResolvedValue({ ok: false, error: ADDRESS })
  const { container } = render(<AcestreamPanel backendReady />)
  await click('Trocar motor')
  await save()
  expect(await screen.findByText('Não foi possível guardar o endereço.')).toBeInTheDocument()
  expect(container.innerHTML).not.toContain('motor.example.test')
  await click('Trocar motor')
  await click('Cancelar')
  expect(screen.queryByLabelText('Endereço do motor AceStream')).not.toBeInTheDocument()
})

it('servidor antigo ou desligado: o cartão não aparece', async () => {
  vi.mocked(fetchAcestreamEngine).mockRejectedValue(new Error('HTTP 404'))
  const { container, rerender } = render(<AcestreamPanel backendReady={false} />)
  rerender(<AcestreamPanel backendReady />)
  await vi.waitFor(() => expect(fetchAcestreamEngine).toHaveBeenCalledTimes(1))
  expect(container).toBeEmptyDOMElement()
})
