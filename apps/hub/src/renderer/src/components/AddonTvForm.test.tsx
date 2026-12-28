import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAddonPairStatus, sendAddonToTv } from '@/api/client'
import type { AddonPairStatus } from '@/api/client'
import { stashTvCode } from '@/lib/addonLink'
import AddonTvForm from './AddonTvForm'

vi.mock('@/api/client', () => ({ fetchAddonPairStatus: vi.fn(), sendAddonToTv: vi.fn() }))

const url = 'https://addon.exemplo.invalid/cfg/manifest.json'
const addon = { id: 'org.exemplo.um', name: 'Addon Um', version: '1.0.0', description: '', logo: '' }

const codeField = () => screen.getByLabelText('Código da TV')
const urlField = () => screen.getByLabelText('Endereço para enviar')
const button = () => screen.getByRole('button', { name: 'Enviar para a TV' })

function answer(status: AddonPairStatus, error = '') {
  return { ok: true, status, error, expires_in: 100, addon }
}

async function send(code = 'ktr-4x9') {
  fireEvent.change(codeField(), { target: { value: code } })
  fireEvent.change(urlField(), { target: { value: ` ${url} ` } })
  await act(async () => { fireEvent.submit(screen.getByRole('form', { name: 'Enviar addon para a TV' })) })
}

const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

describe('AddonTvForm', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.useFakeTimers()
    vi.mocked(sendAddonToTv).mockResolvedValue({ ok: true, status: 'received', receipt: 'recibo', expires_in: 9, poll_seconds: 3, addon })
  })
  afterEach(() => {
    vi.useRealTimers()
    sessionStorage.clear()
  })

  it('envia o código normalizado e acompanha até a TV instalar', async () => {
    vi.mocked(fetchAddonPairStatus).mockResolvedValueOnce(answer('received')).mockResolvedValueOnce(answer('installed'))
    render(<AddonTvForm disabled={false} />)
    await send()
    expect(sendAddonToTv).toHaveBeenCalledWith('KTR4X9', url)
    expect(screen.getByRole('status')).toHaveTextContent('Addon Um conferido e enviado. Esperando a TV instalar…')
    expect(codeField()).toHaveValue('')
    expect(urlField()).toHaveValue('')
    await wait(3000)
    expect(fetchAddonPairStatus).toHaveBeenCalledWith('recibo')
    expect(screen.getByRole('status')).toHaveTextContent('Esperando a TV')
    await wait(3000)
    expect(screen.getByRole('status')).toHaveTextContent('Addon Um foi instalado na TV.')
    await wait(30_000)
    expect(fetchAddonPairStatus).toHaveBeenCalledTimes(2)
  })

  it.each([
    ['failed', 'memória cheia', 'A TV recebeu Addon Um, mas não instalou: memória cheia'],
    ['failed', '', 'A TV recebeu Addon Um, mas não instalou.'],
    ['expired', '', 'A TV não confirmou a instalação de Addon Um.'],
  ] as const)('mostra o fim %s %s', async (status, error, text) => {
    vi.mocked(fetchAddonPairStatus).mockResolvedValue(answer(status, error))
    render(<AddonTvForm disabled={false} />)
    await send()
    await wait(3000)
    expect(screen.getByRole('status')).toHaveTextContent(text)
  })

  it('insiste numa queda de rede, até o prazo da TV', async () => {
    vi.mocked(fetchAddonPairStatus).mockRejectedValue(new Error('sem rede'))
    render(<AddonTvForm disabled={false} />)
    await send()
    await wait(3000)
    await wait(3000)
    expect(screen.getByRole('status')).toHaveTextContent('Esperando a TV')
    await wait(3000)
    expect(screen.getByRole('status')).toHaveTextContent('não confirmou')
    expect(fetchAddonPairStatus).toHaveBeenCalledTimes(3)
  })

  it('para de consultar ao sair da tela, mesmo com a consulta no ar', async () => {
    let finish: (value: ReturnType<typeof answer>) => void = () => undefined
    vi.mocked(fetchAddonPairStatus).mockReturnValue(new Promise(resolve => { finish = resolve }))
    const { unmount } = render(<AddonTvForm disabled={false} />)
    await send()
    await wait(3000)
    unmount()
    finish(answer('received'))
    await wait(30_000)
    expect(fetchAddonPairStatus).toHaveBeenCalledTimes(1)
  })

  it('mantém os campos quando o servidor recusa e oferece a configuração', async () => {
    vi.mocked(sendAddonToTv).mockResolvedValueOnce({ ok: false, error: 'precisa ser configurado', configure_url: 'https://addon.exemplo.invalid/configure' })
    render(<AddonTvForm disabled={false} />)
    await send()
    expect(screen.getByRole('alert')).toHaveTextContent('precisa ser configurado')
    expect(screen.getByRole('link', { name: 'Configurar o addon no navegador' })).toHaveAttribute('href', 'https://addon.exemplo.invalid/configure')
    expect(codeField()).toHaveValue('ktr-4x9')

    vi.mocked(sendAddonToTv).mockRejectedValueOnce(new Error('código inválido ou vencido'))
    await send()
    expect(screen.getByRole('alert')).toHaveTextContent('código inválido ou vencido')
    expect(screen.queryByRole('link')).not.toBeInTheDocument()

    vi.mocked(sendAddonToTv).mockResolvedValueOnce({ ok: false, error: 'recusado' })
    await send()
    expect(screen.getByRole('alert')).toHaveTextContent('recusado')
    vi.mocked(sendAddonToTv).mockRejectedValueOnce('falhou')
    await send()
    expect(screen.getByRole('alert')).toHaveTextContent('falhou')
  })

  it('só envia com código inteiro, endereço e servidor pronto', async () => {
    const { rerender } = render(<AddonTvForm disabled={false} />)
    expect(button()).toBeDisabled()
    await send('KTR')
    expect(sendAddonToTv).not.toHaveBeenCalled()
    fireEvent.change(codeField(), { target: { value: 'KTR 4X9' } })
    expect(button()).toBeEnabled()
    rerender(<AddonTvForm disabled={true} />)
    expect(button()).toBeDisabled()
  })

  it('preenche o código do QR, na abertura e com a tela já aberta', () => {
    stashTvCode('KTR4X9')
    render(<AddonTvForm disabled={false} />)
    expect(codeField()).toHaveValue('KTR4X9')
    expect(urlField()).toHaveFocus()
    act(() => stashTvCode('BCD234'))
    expect(codeField()).toHaveValue('BCD234')
  })
})
