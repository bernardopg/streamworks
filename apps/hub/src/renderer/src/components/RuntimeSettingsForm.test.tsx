import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import RuntimeSettingsForm, { fieldError } from './RuntimeSettingsForm'
import type { RuntimeSetting, RuntimeSettingsResponse } from '@/api/client'

const api = vi.hoisted(() => ({ getRuntimeSettings: vi.fn(), saveRuntimeSettings: vi.fn() }))
vi.mock('@/api/client', () => api)

const setting = (over: Partial<RuntimeSetting>): RuntimeSetting => ({
  key: 'K', group: 'Validação', label: 'Rótulo', help: '', kind: 'int', minimum: null, maximum: null, choices: [], ...over,
})

const data: RuntimeSettingsResponse = {
  ok: true,
  settings: [
    setting({ key: 'IPTV_PRESET_WORKERS', label: 'Workers do preset', help: 'Sobrescreve os workers.', minimum: 1, maximum: 64 }),
    setting({ key: 'IPTV_LOGO_SCAN', label: 'Varredura de logos', kind: 'bool', group: 'Logos' }),
    setting({ key: 'STREAMWORKS_PIPELINE_PRESET', label: 'Preset do pipeline', kind: 'choice', group: 'Execução', choices: ['moderate', 'sweet-full'] }),
  ],
  values: { IPTV_PRESET_WORKERS: '24' },
  origins: { IPTV_PRESET_WORKERS: '.env', STREAMWORKS_PIPELINE_PRESET: '.env' },
  base: { IPTV_PRESET_WORKERS: '56', STREAMWORKS_PIPELINE_PRESET: 'sweet-full' },
}

describe('RuntimeSettingsForm', () => {
  beforeEach(() => {
    api.getRuntimeSettings.mockReset().mockResolvedValue(data)
    api.saveRuntimeSettings.mockReset().mockImplementation(async (env: Record<string, string>) => ({ ok: true, env }))
  })

  it('valida limites como o backend', () => {
    const workers = data.settings[0]
    expect(fieldError(workers, '')).toBeNull()
    expect(fieldError(workers, 'abc')).toBe('número inválido')
    expect(fieldError(workers, '1.5')).toBe('esperado inteiro')
    expect(fieldError(workers, '0')).toBe('mínimo 1')
    expect(fieldError(workers, '99')).toBe('máximo 64')
    expect(fieldError(data.settings[1], 'x')).toBeNull()
  })

  it('mostra de onde vem cada valor, agrupa e busca', async () => {
    const user = userEvent.setup()
    render(<RuntimeSettingsForm backendReady />)
    expect(await screen.findByText('Definido na UI. Herdado de .env: 56. Entre 1 e 64.')).toBeInTheDocument()
    expect(screen.getByText('Herdado de .env: sweet-full.')).toBeInTheDocument()
    expect(screen.getByText('Herdado de código: automático.')).toBeInTheDocument()
    expect(screen.getByText('1 de 1 ajustados')).toBeInTheDocument()

    await user.type(screen.getByRole('searchbox', { name: 'Buscar ajuste' }), 'logo')
    expect(screen.queryByText('Workers do preset')).toBeNull()
    expect(screen.getByText('Varredura de logos')).toBeInTheDocument()
    await user.clear(screen.getByRole('searchbox', { name: 'Buscar ajuste' }))
    await user.type(screen.getByRole('searchbox', { name: 'Buscar ajuste' }), 'zzz')
    expect(screen.getByText('Nenhum ajuste para esta busca.')).toBeInTheDocument()
  })

  it('salva só os campos ajustados e restaura um campo', async () => {
    const user = userEvent.setup()
    render(<RuntimeSettingsForm backendReady />)
    const save = await screen.findByRole('button', { name: 'Salvar' })
    expect(save).toBeDisabled()
    await user.click(screen.getByRole('switch', { name: /Varredura de logos/ }))
    await user.selectOptions(screen.getByLabelText(/Preset do pipeline/), 'moderate')
    // Restaurar o primeiro campo (workers) devolve o valor ao .env.
    await user.click(screen.getAllByRole('button', { name: 'Restaurar' })[0])
    await user.click(save)
    await waitFor(() => expect(api.saveRuntimeSettings).toHaveBeenCalled())
    expect(api.saveRuntimeSettings.mock.calls[0][0]).toEqual({ IPTV_LOGO_SCAN: '1', STREAMWORKS_PIPELINE_PRESET: 'moderate' })
    expect(await screen.findByText(/Vale a partir do próximo run/)).toBeInTheDocument()
  })

  it('bloqueia o envio com valor fora do limite e mostra falha de leitura', async () => {
    const user = userEvent.setup()
    render(<RuntimeSettingsForm backendReady />)
    const workers = await screen.findByLabelText(/Workers do preset/)
    await user.clear(workers)
    await user.type(workers, '999')
    expect(screen.getByText('máximo 64')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Salvar' })).toBeDisabled()
  })

  it('mostra o erro quando a leitura falha', async () => {
    api.getRuntimeSettings.mockRejectedValueOnce(new Error('sem backend'))
    render(<RuntimeSettingsForm backendReady />)
    expect(await screen.findByText('sem backend')).toBeInTheDocument()
  })
})

it('mostra o padrão, o consumidor e a versão que o último run usou', async () => {
  const user = userEvent.setup()
  const info = { ...data, settings: [setting({ default: 0, consumers: ['scheduler'], apply: 'immediate' })], values: {}, version: 'a', run_version: 'a' }
  api.getRuntimeSettings.mockResolvedValueOnce(info).mockResolvedValueOnce({ ...info, values: { K: '4' }, version: 'b' })
  api.saveRuntimeSettings.mockResolvedValueOnce({ ok: true })
  render(<RuntimeSettingsForm backendReady />)
  expect(await screen.findByText(/Último run usou esta versão/)).toBeVisible()
  expect(screen.getByText('scheduler · Vale já')).toBeVisible()
  await user.type(screen.getByPlaceholderText('0'), '4')
  await user.click(screen.getByText('Salvar'))
  expect(await screen.findByText(/Versão b · Último run usou outra versão \(a\)/)).toBeVisible()
})

it('mostra o diff e a herança antes de salvar', async () => {
  api.getRuntimeSettings.mockResolvedValue({ ...data, origins: { IPTV_PRESET_WORKERS: 'compose' } })
  render(<RuntimeSettingsForm backendReady />)
  await userEvent.click(await screen.findByRole('button', { name: 'Restaurar' }))
  expect(screen.getByLabelText('Alterações pendentes')).toHaveTextContent('24 (UI) → 56 (compose)')
})
