import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ConfigListPanel from './ConfigListPanel'
import type { ConfigItem, ConfigItemsResponse } from '@/api/client'

const api = vi.hoisted(() => ({ getConfigItems: vi.fn(), applyConfigItem: vi.fn() }))
vi.mock('@/api/client', () => api)

const base = { line: 1, reason: '', state_date: '', auto: false, updated_at: '', updated_by: '' }
const sources: ConfigItem[] = [
  { ...base, id: 'br-pluto', name: 'br-pluto', url: 'https://example.org/p.m3u', group: 'country/br/fast', notes: 'Pluto TV', state: 'active', stats: { success_rate: 81.5, valid: 40, fetch_status: 'ok', lines: 120 } },
  { ...base, id: 'br-ruim', line: 2, name: 'br-ruim', url: 'https://example.org/r.m3u', group: 'country/br/community', notes: '', state: 'quarantine', reason: '2% valido, cofre 12 2026-05-20', state_date: '2026-05-20', auto: true },
]

function response(items: ConfigItem[]): ConfigItemsResponse {
  return {
    ok: true, kind: 'sources', file: 'sources.txt', states: ['active', 'quarantine', 'disabled'],
    counts: { active: items.filter(i => i.state === 'active').length, quarantine: items.filter(i => i.state === 'quarantine').length, disabled: 0 },
    total: items.length, modified_at: '2026-12-01T10:00:00+00:00', items,
  }
}

describe('ConfigListPanel', () => {
  beforeEach(() => {
    api.getConfigItems.mockReset().mockResolvedValue(response(sources))
    api.applyConfigItem.mockReset().mockResolvedValue({ ok: true })
  })

  it('lista com estado, taxa, data e filtra por estado e busca', async () => {
    const user = userEvent.setup()
    render(<ConfigListPanel kind="sources" backendReady />)
    expect(await screen.findByText('br-pluto')).toBeInTheDocument()
    expect(screen.getByText('81,5%')).toBeInTheDocument()
    expect(screen.getByText('20/05/2026')).toBeInTheDocument()
    expect(screen.getByText('auto')).toBeInTheDocument()
    expect(screen.getByText(/2 de 2/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^Quarentena/ }))
    expect(screen.queryByText('br-pluto')).toBeNull()
    expect(screen.getByText('br-ruim')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Todos/ }))
    await user.type(screen.getByRole('searchbox'), 'nada disso')
    expect(screen.getByText('Nenhum item para este filtro.')).toBeInTheDocument()
  })

  it('mostra e filtra pelo tipo medido, sem inventar tipo para quem não tem medição', async () => {
    const user = userEvent.setup()
    api.getConfigItems.mockResolvedValue(response([
      { ...sources[0], type: 'vod', linear: 20, vod: 9980, measured_at: '2026-12-27' },
      { ...sources[1], type: 'unknown' },
    ]))
    render(<ConfigListPanel kind="sources" backendReady />)
    const item = await screen.findByRole('button', { name: 'Editar br-pluto' })
    expect(within(item).getByText('Cinema')).toHaveAttribute('title', expect.stringContaining('20 canais e 9.980 títulos em 27/12/2026'))
    expect(within(screen.getByRole('button', { name: 'Editar br-ruim' })).queryByText('Sem medição')).toBeNull()
    await user.selectOptions(screen.getByLabelText('Filtrar por tipo'), 'Sem medição')
    expect(screen.queryByText('br-pluto')).toBeNull()
    expect(screen.getByText('br-ruim')).toBeVisible()
  })

  it('não oferece o filtro de tipo a um servidor que não mede', async () => {
    render(<ConfigListPanel kind="sources" backendReady />)
    await screen.findByText('br-pluto')
    expect(screen.queryByLabelText('Filtrar por tipo')).toBeNull()
  })

  it('reativa pela ação rápida e avisa o resultado', async () => {
    const user = userEvent.setup()
    render(<ConfigListPanel kind="sources" backendReady />)
    await user.click(await screen.findByRole('button', { name: 'Reativar br-ruim' }))
    expect(api.applyConfigItem).toHaveBeenCalledWith('sources', { action: 'state', id: 'br-ruim', state: 'active' })
    expect(await screen.findByRole('status')).toHaveTextContent('br-ruim: ativa.')
    expect(api.getConfigItems).toHaveBeenCalledTimes(2)
  })

  it('abre o card, valida no campo e salva campos e estado', async () => {
    const user = userEvent.setup()
    render(<ConfigListPanel kind="sources" backendReady />)
    await user.click(await screen.findByRole('button', { name: 'Editar br-pluto' }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('Sucesso no último run')).toBeInTheDocument()
    expect(within(dialog).getByText('ok · 120 linhas')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Salvar' })).toBeDisabled()

    const url = within(dialog).getByLabelText(/URL da lista/)
    await user.clear(url)
    await user.type(url, 'ftp://errado')
    expect(within(dialog).getByText(/Precisa começar com http/)).toBeInTheDocument()
    await user.clear(url)
    await user.type(url, 'https://example.org/novo.m3u')
    await user.click(within(dialog).getByRole('radio', { name: /Quarentena/ }))
    await user.type(within(dialog).getByLabelText('Motivo da mudança'), 'fora do ar')
    await user.click(within(dialog).getByRole('button', { name: 'Salvar' }))

    await waitFor(() => expect(api.applyConfigItem).toHaveBeenCalledTimes(2))
    expect(api.applyConfigItem.mock.calls[0][1]).toMatchObject({ action: 'update', id: 'br-pluto', fields: { url: 'https://example.org/novo.m3u' } })
    expect(api.applyConfigItem.mock.calls[1][1]).toEqual({ action: 'state', id: 'br-pluto', state: 'quarantine', reason: 'fora do ar' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('adiciona um item novo e mostra o erro do servidor no card', async () => {
    const user = userEvent.setup()
    api.applyConfigItem.mockResolvedValueOnce({ ok: false, error: 'a fonte br-pluto já usa esta URL' })
    render(<ConfigListPanel kind="sources" backendReady />)
    await user.click(await screen.findByRole('button', { name: 'Adicionar fonte' }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('Nova fonte')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Adicionar' }))
    expect(api.applyConfigItem).not.toHaveBeenCalled()
    await user.type(within(dialog).getByLabelText(/Nome/), 'br-nova')
    await user.type(within(dialog).getByLabelText(/URL da lista/), 'https://example.org/p.m3u')
    await user.click(within(dialog).getByRole('button', { name: 'Adicionar' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('já usa esta URL')
    expect(api.applyConfigItem.mock.calls[0][1]).toMatchObject({ action: 'add', state: 'active', fields: { name: 'br-nova', group: '' } })
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('apaga com confirmação e desfaz', async () => {
    const user = userEvent.setup()
    render(<ConfigListPanel kind="sources" backendReady />)
    await user.click(await screen.findByRole('button', { name: 'Editar br-ruim' }))
    await user.click(screen.getByRole('button', { name: 'Apagar' }))
    await user.click(screen.getByRole('button', { name: 'Não' }))
    await user.click(screen.getByRole('button', { name: 'Apagar' }))
    api.applyConfigItem.mockResolvedValueOnce({ ok: true, action: 'delete', id: 'br-ruim', op: 'op-1' })
    await user.click(screen.getByRole('button', { name: 'Sim, apagar' }))
    expect(api.applyConfigItem).toHaveBeenCalledWith('sources', { action: 'delete', id: 'br-ruim' })
    // Só a identidade: o servidor recria o item pelo registro de auditoria.
    api.applyConfigItem.mockResolvedValueOnce({ ok: true, action: 'add', id: 'br-ruim' })
    await user.click(await screen.findByRole('button', { name: 'Desfazer' }))
    expect(api.applyConfigItem).toHaveBeenLastCalledWith('sources', { action: 'restore', id: 'br-ruim', op: 'op-1' })
    expect(await screen.findByText('Item restaurado no fim da lista.')).toBeInTheDocument()
  })

  it('mostra erro de leitura com nova tentativa e pagina listas longas', async () => {
    const user = userEvent.setup()
    api.getConfigItems.mockRejectedValueOnce(new Error('sem rede'))
    const many: ConfigItem[] = Array.from({ length: 60 }, (_, i) => ({
      ...base, id: `h${i}.tv`, line: i + 1, host: `h${i}.tv`, note: '', state: i === 0 ? 'ignored' : 'blocked', expires: i === 1 ? '2026-12-20' : '',
    }))
    render(<ConfigListPanel kind="blocked_hosts" backendReady />)
    expect(await screen.findByRole('alert')).toHaveTextContent('sem rede')
    api.getConfigItems.mockResolvedValue({ ...response(many), kind: 'blocked_hosts', file: 'blocked_hosts.txt', states: ['blocked', 'ignored'], counts: { blocked: 59, ignored: 1 } })
    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByText('h0.tv')).toBeInTheDocument()
    expect(screen.getByText('expira 20/12/2026')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Bloquear h0.tv' })).toBeInTheDocument()
    expect(screen.queryByText('h55.tv')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Mostrar mais 10' }))
    expect(screen.getByText('h55.tv')).toBeInTheDocument()
  })

  it('não busca nada sem backend', () => {
    render(<ConfigListPanel kind="filters" backendReady={false} />)
    expect(api.getConfigItems).not.toHaveBeenCalled()
    expect(screen.getByLabelText('Carregando filtros')).toBeInTheDocument()
  })
})

it('confirma o lote, continua após falha e restaura somente os apagados', async () => {
  const user = userEvent.setup()
  api.getConfigItems.mockResolvedValue(response(sources))
  api.applyConfigItem.mockReset().mockRejectedValueOnce(new Error('conflito')).mockResolvedValue({ ok: true, op: 'op-2' })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
  render(<ConfigListPanel kind="sources" backendReady />)
  await user.click(await screen.findByLabelText('Selecionar página'))
  await user.click(screen.getByText('Apagar seleção'))
  expect(api.applyConfigItem).not.toHaveBeenCalled()
  await user.click(screen.getByText('Apagar seleção'))
  expect(await screen.findByRole('alert')).toHaveTextContent('br-pluto: conflito')
  expect(screen.getByRole('status')).toHaveTextContent('br-ruim')
  await user.click(screen.getByText('Desfazer'))
  expect(api.applyConfigItem).toHaveBeenCalledTimes(3)
  expect(api.applyConfigItem.mock.calls[2][1]).toEqual({ action: 'restore', id: 'br-ruim', op: 'op-2' })
  confirm.mockRestore()
})

it('limita o lote ao filtro e permite desfazer a quarentena', async () => {
  const user = userEvent.setup()
  api.getConfigItems.mockResolvedValue(response(sources))
  api.applyConfigItem.mockReset().mockResolvedValue({ ok: true })
  render(<ConfigListPanel kind="sources" backendReady />)
  await user.click(await screen.findByLabelText('Selecionar página'))
  await user.type(screen.getByRole('searchbox'), 'pluto')
  expect(screen.queryByText('Apagar seleção')).toBeNull()
  await user.click(screen.getByLabelText('Selecionar br-pluto'))
  await user.click(screen.getByText('Pôr em quarentena'))
  await user.click(await screen.findByText('Desfazer'))
  expect(api.applyConfigItem.mock.calls.map(call => call[1])).toEqual([
    { action: 'state', id: 'br-pluto', state: 'quarantine' },
    { action: 'state', id: 'br-pluto', state: 'active' },
  ])
})

it('bloqueia somente os hosts liberados e não oferece ações de fonte', async () => {
  const user = userEvent.setup()
  const host = { ...base, id: 'local.invalid', host: 'local.invalid', state: 'ignored' }
  api.getConfigItems.mockResolvedValue({ ...response([host]), kind: 'blocked_hosts', states: ['blocked', 'ignored'] })
  api.applyConfigItem.mockReset().mockResolvedValue({ ok: true })
  render(<ConfigListPanel kind="blocked_hosts" backendReady />)
  await user.click(await screen.findByLabelText('Selecionar página'))
  expect(screen.queryByText('Pôr em quarentena')).toBeNull()
  expect(screen.getByText('Liberar seleção')).toBeDisabled()
  await user.click(screen.getByText('Bloquear seleção'))
  expect(api.applyConfigItem).toHaveBeenCalledWith('blocked_hosts', { action: 'state', id: host.id, state: 'blocked' })
  await user.click(await screen.findByText('Desfazer'))
  expect(api.applyConfigItem).toHaveBeenLastCalledWith('blocked_hosts', { action: 'state', id: host.id, state: 'ignored' })
})

it('edita aliases com revisão e desfaz pelo id novo', async () => {
  const user = userEvent.setup()
  const row = { ...base, id: 'original', country: 'br', slug: 'canal', url: 'https://logo.test/a', state: 'active' }
  api.getConfigItems.mockResolvedValue({ ...response([row]), kind: 'logo_aliases', revision: 'r1', states: ['active', 'disabled'] })
  api.applyConfigItem.mockReset().mockResolvedValue({ ok: true, id: 'novo', revision: 'r2' })
  render(<ConfigListPanel backendReady kind="logo_aliases" />)
  await user.click(await screen.findByText('canal'))
  await user.type(screen.getByLabelText(/URL do logo/), 'b')
  await user.click(screen.getByRole('button', { name: /Salvar/ }))
  expect(api.applyConfigItem).toHaveBeenCalledWith('logo_aliases', expect.objectContaining({ revision: 'r1', action: 'update' }))
  await user.click(await screen.findByText('Desfazer'))
  expect(api.applyConfigItem).toHaveBeenLastCalledWith('logo_aliases', expect.objectContaining({ action: 'restore', id: 'novo' }))
})

it('edita uma fonte com credencial sem pedir nem inventar a senha', async () => {
  const user = userEvent.setup()
  const url = 'https://***@painel.test/lista.m3u?pass=***'
  api.getConfigItems.mockResolvedValue(response([{ ...sources[0], url }]))
  api.applyConfigItem.mockReset().mockResolvedValue({ ok: true, action: 'update', id: 'br-pluto', op: 'op-3' })
  render(<ConfigListPanel kind="sources" backendReady />)
  await user.click(await screen.findByRole('button', { name: 'Editar br-pluto' }))
  const field = screen.getByLabelText(/URL da lista/)
  expect(field).toHaveValue(url)
  expect(screen.getByText(/esconde a credencial gravada/)).toBeInTheDocument()

  // Mudar outra parte com a máscara presente não chega ao servidor.
  await user.type(field, 'x')
  expect(screen.getByText(/Escreva o endereço completo/)).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Salvar' }))
  expect(api.applyConfigItem).not.toHaveBeenCalled()

  // Endereço intocado volta como veio; a descrição muda.
  await user.type(field, '{Backspace}')
  await user.type(screen.getByLabelText(/Descrição/), ' nova')
  await user.click(screen.getByRole('button', { name: 'Salvar' }))
  expect(api.applyConfigItem.mock.calls[0][1]).toMatchObject({ action: 'update', fields: { url, notes: 'Pluto TV nova' } })
  await user.click(await screen.findByText('Desfazer'))
  expect(api.applyConfigItem).toHaveBeenLastCalledWith('sources', { action: 'restore', id: 'br-pluto', op: 'op-3' })
  expect(await screen.findByText('Restaurado (1): br-pluto')).toBeInTheDocument()
})
