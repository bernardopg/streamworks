import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import AuditPanel from './AuditPanel'
import SecretsPanel from './SecretsPanel'
import { getSecrets } from '@/api/client'

const secret = { key: 'TEST', label: 'Integração', help: 'Uso local', defined: false, source: '', revocable: false, apply: 'restart' }
const change = { id: 'lista', actor: 'operador', at: '2026-01-02T12:00:00Z', action: 'state', before: { state: 'active', url: 'privada' }, after: { state: 'disabled' } }
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('consulta e filtra a auditoria sem expor URL ou valor de segredo', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ changes: [change] }))
    .mockResolvedValueOnce(Response.json({ changes: [{ ...change, id: 'TEST', before: 'privado', after: { value: 'definido' } }] }))
  vi.stubGlobal('fetch', fetch)
  render(<AuditPanel backendReady />)
  expect(await screen.findByText(/operador/)).toHaveTextContent('02/01/2026')
  expect(screen.getByText(/Ativa/)).not.toHaveTextContent('privada')
  expect(screen.getByText('Desligada')).toBeVisible()
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'ausente' } })
  expect(screen.getByText('Nenhuma alteração encontrada.')).toBeVisible()
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'secrets' } })
  expect(await screen.findByText('Definido')).toBeVisible()
  expect(screen.queryByText(/privado/)).toBeNull()
  expect(fetch.mock.calls[1][0]).toContain('/api/config-items?kind=secrets&audit=1')
})

it('lê o histórico de aliases, EPGs e seeds', async () => {
  const user = userEvent.setup()
  const fetch = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ changes: [change] })))
  vi.stubGlobal('fetch', fetch)
  render(<AuditPanel backendReady />)
  for (const [label, kind] of [['Fontes do Cinema', 'vod_sources'], ['Aliases de logo', 'logo_aliases'], ['EPGs', 'epgs'], ['Seeds de descoberta', 'discovery_seeds']]) {
    await user.selectOptions(screen.getByLabelText('Tipo de alteração'), label)
    expect(await screen.findByText(/Desligad[ao]/)).toBeVisible()
    expect(fetch.mock.lastCall?.[0]).toContain(`kind=${kind}&audit=1`)
  }
})

it('oculta a seção no servidor antigo mesmo quando o 404 explica o erro', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ error: 'rota desconhecida' }, { status: 404 })))
  expect(await getSecrets()).toEqual([])
})

it('define, troca sem preencher a senha, trata 400 e confirma a revogação', async () => {
  const user = userEvent.setup()
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ secrets: [secret] }))
    .mockResolvedValueOnce(Response.json({ ok: true, secret: { ...secret, defined: true, revocable: true, source: 'ui' } }))
    .mockResolvedValueOnce(Response.json({ error: 'eco-sintetico' }, { status: 400 }))
    .mockResolvedValueOnce(Response.json({ ok: true, secret }))
  vi.stubGlobal('fetch', fetch)
  vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
  render(<SecretsPanel backendReady />)
  await user.click(await screen.findByText('Segredos'))
  await user.click(screen.getByText('Definir'))
  const field = screen.getByLabelText(/Novo valor/)
  expect(field).toHaveAttribute('type', 'password')
  await user.type(field, 'sintetico')
  await user.click(screen.getByText('Salvar segredo'))
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ action: 'set', key: 'TEST', value: 'sintetico' })
  await user.click(await screen.findByText('Trocar'))
  expect(screen.getByLabelText(/Novo valor/)).toHaveValue('')
  await user.type(screen.getByLabelText(/Novo valor/), 'eco-sintetico')
  await user.click(screen.getByText('Salvar segredo'))
  expect(await screen.findByRole('alert')).not.toHaveTextContent('eco-sintetico')
  await user.click(screen.getByText('Revogar'))
  expect(fetch).toHaveBeenCalledTimes(3)
  await user.click(screen.getByText('Revogar'))
  expect(await screen.findByText('Ausente')).toBeVisible()
  expect(JSON.parse(fetch.mock.calls[3][1].body)).toEqual({ action: 'revoke', key: 'TEST' })
})

it('mostra a mudança do padrão para zero e o erro de outra lista', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(Response.json({ changes: [] }))
    .mockResolvedValueOnce(Response.json({ changes: [{ ...change, id: 'LIMIT', before: { value: '' }, after: { value: 0 } }] }))
    .mockRejectedValueOnce(new Error('sem rede')))
  render(<AuditPanel backendReady />)
  expect(await screen.findByText('Nenhuma alteração encontrada.')).toBeVisible()
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'runtime-settings' } })
  expect(await screen.findByText('Padrão')).toBeVisible()
  expect(screen.getByText('0')).toBeVisible()
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'filters' } })
  expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível ler o histórico')
})
