import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { addRemoteServer, configureAddon, createAddonList, fetchAddons, installAddon, loginRemoteServer, refreshAddon, removeAddon, testRemoteServer, updateAddon } from '@/api/client'
import { stashAddonLink } from '@/lib/addonLink'
import type { AddonListInfo, AddonRecord } from '@/api/client'
import AddonsPanel from './AddonsPanel'

vi.mock('@/api/client', () => ({
  fetchAddons: vi.fn(),
  configureAddon: vi.fn(),
  createAddonList: vi.fn(),
  installAddon: vi.fn(),
  updateAddon: vi.fn(),
  removeAddon: vi.fn(),
  refreshAddon: vi.fn(),
  addRemoteServer: vi.fn(),
  loginRemoteServer: vi.fn(),
  testRemoteServer: vi.fn(),
  fetchDebridServices: vi.fn(async () => ({ ok: true, services: [] })),
  fetchAcestreamEngine: vi.fn(async () => { throw new Error('HTTP 404') }),
}))

const addon: AddonRecord = {
  id: 'org.exemplo.um',
  name: 'Addon Um',
  description: '<b>Catálogo</b> de teste',
  version: '1.0.0',
  logo: '',
  types: ['movie'],
  resources: ['catalog', 'stream', 'outro'],
  catalogs: 2,
  adult: false,
  p2p: false,
  configurable: false,
  position: 0,
  enabled: true,
  adult_allowed: false,
  health: 'ok',
  failures: 0,
  last_error_message: '',
}

const second: AddonRecord = {
  ...addon,
  id: 'org.exemplo.dois',
  name: 'Addon Dois',
  description: '',
  logo: 'https://addon.exemplo.invalid/logo.png',
  catalogs: 1,
  adult: true,
  p2p: true,
  position: 1,
  health: 'paused',
  failures: 5,
  last_error_message: 'o addon não respondeu a tempo',
}

function listed(...addons: AddonRecord[]) {
  vi.mocked(fetchAddons).mockResolvedValue({ ok: true, addons, limits: { addons: 32 } })
}

const list: AddonRecord = { ...addon, id: 'lista.0123456789', name: 'Minha lista', description: 'Lista M3U: 1200 canais, 1 filmes e 0 séries.', types: ['tv', 'movie'] }
const listInfo: AddonListInfo = { kind: 'm3u', live: 1200, movies: 1, series: 0, refreshed_at: 1_800_000_000, error: '' }

describe('AddonsPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('mostra a lista do usuário com tipo, contagens e erro de releitura', async () => {
    vi.mocked(fetchAddons).mockResolvedValue({
      ok: true,
      addons: [list, addon],
      limits: { addons: 32 },
      lists: { [list.id]: { ...listInfo, error: 'o addon não respondeu a tempo' } },
    })
    vi.mocked(refreshAddon).mockResolvedValue({ ok: true, addon: list })
    vi.mocked(removeAddon).mockResolvedValue({ ok: true })
    render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByText('Minha lista')).toBeInTheDocument()
    const badge = screen.getAllByText('Lista M3U').find(node => node.tagName === 'SPAN')
    expect(badge).toBeDefined()
    expect(screen.getByText('1.200 canais · 1 filme')).toBeInTheDocument()
    expect(screen.getByText(/Não foi possível reler a lista: o addon não respondeu a tempo/)).toBeInTheDocument()
    // A descrição e a versão do addon interno não aparecem; as do addon comum, sim.
    expect(screen.queryByText(/Lista M3U: 1200 canais/)).not.toBeInTheDocument()
    expect(screen.getAllByText('v1.0.0')).toHaveLength(1)

    fireEvent.click(screen.getByRole('button', { name: 'Atualizar Minha lista' }))
    expect(await screen.findByText('Lista relida.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Remover Minha lista' }))
    expect(await screen.findByText('Lista removida, com a credencial.')).toBeInTheDocument()
  })

  it('conecta, testa, entra de novo e remove um servidor remoto', async () => {
    const server: AddonRecord = { ...addon, id: 'servidor.0123456789', name: 'Casa', description: 'Jellyfin 12.4.0: 2 bibliotecas.' }
    const nas: AddonRecord = { ...server, id: 'servidor.9876543210', name: 'NAS', description: 'WebDAV: 1 biblioteca.' }
    const info = { user: 'ana', credential: true, api_key: false, progress: true, partial: false, error: '' }
    vi.mocked(fetchAddons).mockResolvedValue({
      ok: true,
      addons: [server, nas],
      limits: { addons: 32 },
      servers: {
        [server.id]: { kind: 'jellyfin', ...info },
        [nas.id]: { kind: 'webdav', ...info, user: '', credential: false, progress: false, partial: true, error: 'o addon respondeu HTTP 500' },
      },
    })
    vi.mocked(addRemoteServer).mockResolvedValue({ ok: true, addon: server })
    vi.mocked(testRemoteServer).mockResolvedValue({ ok: true, server: { product: 'Jellyfin', version: '12.4.0', libraries: ['Filmes'] } })
    vi.mocked(loginRemoteServer).mockResolvedValue({ ok: true, addon: server })
    vi.mocked(refreshAddon).mockResolvedValue({ ok: true, addon: server })
    vi.mocked(removeAddon).mockResolvedValue({ ok: true })
    render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByText('Usuário ana · credencial guardada · devolve o progresso')).toBeInTheDocument()
    expect(screen.getByText('sem progresso no servidor')).toBeInTheDocument()
    expect(screen.getByText(/passa do limite de leitura/)).toBeInTheDocument()
    expect(screen.getByText(/Último teste ou leitura: o addon respondeu HTTP 500/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Conectar Jellyfin, Emby, Plex ou WebDAV' }))
    fireEvent.change(screen.getByLabelText('Nome do servidor'), { target: { value: 'Casa' } })
    fireEvent.change(screen.getByLabelText('Endereço do servidor'), { target: { value: 'https://jf.exemplo.invalid' } })
    fireEvent.change(screen.getByLabelText('Usuário do servidor'), { target: { value: 'ana' } })
    fireEvent.click(screen.getByRole('button', { name: 'Conectar' }))
    expect(await screen.findByText(/Servidor conectado/)).toBeInTheDocument()
    expect(addRemoteServer).toHaveBeenCalledWith({ kind: 'jellyfin', name: 'Casa', url: 'https://jf.exemplo.invalid', username: 'ana', password: '' })

    fireEvent.click(screen.getByRole('button', { name: 'Testar Casa' }))
    expect(await screen.findByText('Casa respondeu: Jellyfin 12.4.0.')).toBeInTheDocument()
    expect(testRemoteServer).toHaveBeenCalledWith({ id: server.id })

    fireEvent.click(screen.getByRole('button', { name: 'Entrar de novo em Casa' }))
    fireEvent.change(screen.getByLabelText('Usuário do servidor'), { target: { value: 'bia' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(await screen.findByText('Credencial trocada.')).toBeInTheDocument()
    expect(loginRemoteServer).toHaveBeenCalledWith(server.id, { username: 'bia', password: '' })

    fireEvent.click(screen.getByRole('button', { name: 'Atualizar Casa' }))
    expect(await screen.findByText('Bibliotecas relidas.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Remover Casa' }))
    expect(await screen.findByText('Servidor removido, com a credencial.')).toBeInTheDocument()
  })

  it('adiciona uma lista M3U e uma conta Xtream pelo formulário', async () => {
    listed()
    vi.mocked(createAddonList).mockResolvedValue({ ok: true, addon: list })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Nenhum addon instalado')
    fireEvent.change(screen.getByLabelText('Nome'), { target: { value: 'Minha lista' } })
    fireEvent.change(screen.getByLabelText('URL da lista'), { target: { value: 'http://painel.exemplo.invalid/lista.m3u' } })
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }))
    expect(await screen.findByText('Lista adicionada.')).toBeInTheDocument()
    expect(createAddonList).toHaveBeenCalledWith({ kind: 'm3u', name: 'Minha lista', url: 'http://painel.exemplo.invalid/lista.m3u' })

    fireEvent.click(screen.getByRole('radio', { name: 'Conta Xtream' }))
    fireEvent.change(screen.getByLabelText('Nome'), { target: { value: 'Conta' } })
    fireEvent.change(screen.getByLabelText('Servidor'), { target: { value: 'http://painel.exemplo.invalid:8080' } })
    fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: 'u' } })
    fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'segredo' } })
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }))
    expect(await screen.findByText('Conta adicionada.')).toBeInTheDocument()
  })

  it('portal Stalker entra desligado, com o selo de experimental, e é ligado no cartão', async () => {
    const portal: AddonRecord = { ...list, name: 'Meu portal', enabled: false }
    vi.mocked(fetchAddons)
      .mockResolvedValueOnce({ ok: true, addons: [], limits: { addons: 32 } })
      .mockResolvedValue({ ok: true, addons: [portal], limits: { addons: 32 }, lists: { [portal.id]: { ...listInfo, kind: 'stalker', live: 5, movies: 0, guide: true } } })
    vi.mocked(createAddonList).mockResolvedValue({ ok: true, addon: portal })
    vi.mocked(updateAddon).mockResolvedValue({ ok: true, addon: portal })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Nenhum addon instalado')
    fireEvent.click(screen.getByRole('radio', { name: 'Portal Stalker' }))
    fireEvent.change(screen.getByLabelText('Nome'), { target: { value: 'Meu portal' } })
    fireEvent.change(screen.getByLabelText('Endereço do portal'), { target: { value: 'http://portal.exemplo.invalid/c/' } })
    fireEvent.change(screen.getByLabelText('MAC do aparelho'), { target: { value: '00:1A:79:AB:CD:EF' } })
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar' }))
    expect(await screen.findByText(/Portal adicionado, ainda desligado/)).toBeInTheDocument()
    expect(await screen.findByText('Experimental')).toBeInTheDocument()
    expect(screen.getByText('5 canais · com guia')).toBeInTheDocument()
    const enabled = screen.getByRole('checkbox', { name: 'Habilitado' })
    expect(enabled).not.toBeChecked()
    fireEvent.click(enabled)
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith(portal.id, { enabled: true }))
  })

  it('addon que exige configuração não instala e mostra a página dele como link', async () => {
    listed()
    const page = 'https://addon.exemplo.invalid/configure'
    vi.mocked(installAddon).mockResolvedValue({ ok: false, error: 'precisa ser configurado', configure_url: page })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Nenhum addon instalado')
    fireEvent.change(screen.getByLabelText('URL do addon'), { target: { value: 'https://addon.exemplo.invalid/manifest.json' } })
    fireEvent.click(screen.getByRole('button', { name: 'Instalar' }))
    const link = await screen.findByRole('link', { name: 'Abrir página de configuração' })
    // Abre fora do app (navegador do sistema no Electron, outra aba na PWA).
    expect(link).toHaveAttribute('href', page)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByText('Este addon precisa ser configurado antes.')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByLabelText('URL do addon')).toHaveValue('')
  })

  it('addon configurável ganha o botão Configurar, que traz a página atual', async () => {
    listed({ ...addon, configurable: true }, second)
    vi.mocked(configureAddon).mockResolvedValue({ ok: true, configure_url: 'https://addon.exemplo.invalid/cfg/configure' })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Addon Um')
    expect(screen.queryByRole('button', { name: 'Configurar Addon Dois' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Configurar Addon Um' }))
    const link = await screen.findByRole('link', { name: 'Abrir página de configuração' })
    expect(link).toHaveAttribute('href', 'https://addon.exemplo.invalid/cfg/configure')
    expect(configureAddon).toHaveBeenCalledWith('org.exemplo.um')
    expect(screen.getByText(/substitui a configuração atual/)).toBeInTheDocument()

    vi.mocked(configureAddon).mockResolvedValue({ ok: false, error: 'este addon não tem página de configuração' })
    fireEvent.click(screen.getByRole('button', { name: 'Configurar Addon Um' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('não tem página de configuração')
    expect(screen.queryByRole('link', { name: 'Abrir página de configuração' })).not.toBeInTheDocument()
  })

  it('link de addon recebido preenche o campo sem instalar', async () => {
    listed()
    const url = 'https://addon.exemplo.invalid/cfg/manifest.json'
    stashAddonLink(url)
    render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByText(/Link de addon recebido/)).toBeInTheDocument()
    expect(screen.getByLabelText('URL do addon')).toHaveValue(url)
    expect(installAddon).not.toHaveBeenCalled()
    // Outro link com a tela aberta substitui o campo.
    act(() => stashAddonLink('https://outro.exemplo.invalid/manifest.json'))
    expect(screen.getByLabelText('URL do addon')).toHaveValue('https://outro.exemplo.invalid/manifest.json')
  })

  it('mostra o estado vazio e o aviso de responsabilidade', async () => {
    listed()
    render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByText('Nenhum addon instalado')).toBeInTheDocument()
    expect(screen.getByText(/não distribui nem recomenda addons/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Instalar' })).toBeDisabled()
  })

  it('não consulta o servidor antes de o backend ficar pronto', () => {
    render(<AddonsPanel backendReady={false} />)
    expect(fetchAddons).not.toHaveBeenCalled()
  })

  it('lista addons com saúde, selos e texto do addon sem interpretar HTML', async () => {
    listed(addon, second)
    render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByText('Addon Um')).toBeInTheDocument()
    expect(screen.getByText('<b>Catálogo</b> de teste')).toBeInTheDocument()
    expect(screen.getByText('catálogo · streams · outro · 2 fileiras')).toBeInTheDocument()
    expect(screen.getByText('Respondendo')).toBeInTheDocument()
    expect(screen.getByText('Em pausa')).toBeInTheDocument()
    expect(screen.getByText('P2P')).toBeInTheDocument()
    expect(screen.getByText('Última falha: o addon não respondeu a tempo.')).toBeInTheDocument()
    expect(screen.getByText('Oculto até você liberar conteúdo adulto.')).toBeInTheDocument()
    expect(screen.getByText(/2 de 32 addons/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Subir Addon Um' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Descer Addon Dois' })).toBeDisabled()
  })

  it('instala por URL e limpa o campo', async () => {
    listed()
    vi.mocked(installAddon).mockResolvedValue({ ok: true, addon })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Nenhum addon instalado')
    const input = screen.getByLabelText('URL do addon')
    fireEvent.change(input, { target: { value: '  https://addon.exemplo.invalid/manifest.json ' } })
    listed(addon)
    fireEvent.click(screen.getByRole('button', { name: 'Instalar' }))
    expect(await screen.findByText('Addon instalado.')).toBeInTheDocument()
    expect(installAddon).toHaveBeenCalledWith('https://addon.exemplo.invalid/manifest.json')
    expect(input).toHaveValue('')
    expect(screen.getByText('Addon Um')).toBeInTheDocument()
  })

  it('mostra a recusa do servidor e mantém a URL digitada', async () => {
    listed()
    vi.mocked(installAddon).mockResolvedValue({ ok: false, error: 'manifesto com id inválido' })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Nenhum addon instalado')
    const input = screen.getByLabelText('URL do addon')
    fireEvent.change(input, { target: { value: 'https://x.invalid' } })
    fireEvent.submit(input.closest('form')!)
    expect(await screen.findByRole('alert')).toHaveTextContent('manifesto com id inválido')
    expect(input).toHaveValue('https://x.invalid')

    vi.mocked(installAddon).mockResolvedValue({ ok: false })
    fireEvent.submit(input.closest('form')!)
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('O servidor recusou o pedido'))
  })

  it('ordena, habilita, libera adulto, atualiza e remove', async () => {
    listed(addon, second)
    vi.mocked(updateAddon).mockResolvedValue({ ok: true })
    vi.mocked(refreshAddon).mockResolvedValue({ ok: true })
    vi.mocked(removeAddon).mockResolvedValue({ ok: true })
    render(<AddonsPanel backendReady={true} />)
    await screen.findByText('Addon Dois')

    fireEvent.click(screen.getByRole('button', { name: 'Descer Addon Um' }))
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith('org.exemplo.um', { position: 1 }))
    fireEvent.click(await screen.findByRole('button', { name: 'Subir Addon Dois' }))
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith('org.exemplo.dois', { position: 0 }))
    await waitFor(() => expect(screen.getAllByLabelText('Habilitado')[0]).toBeEnabled())
    fireEvent.click(screen.getAllByLabelText('Habilitado')[0])
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith('org.exemplo.um', { enabled: false }))
    await waitFor(() => expect(screen.getByLabelText('Liberar conteúdo adulto')).toBeEnabled())
    fireEvent.click(screen.getByLabelText('Liberar conteúdo adulto'))
    await waitFor(() => expect(updateAddon).toHaveBeenCalledWith('org.exemplo.dois', { adult_allowed: true }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Atualizar Addon Um' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'Atualizar Addon Um' }))
    expect(await screen.findByText('Manifesto atualizado.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Remover Addon Dois' }))
    expect(await screen.findByText('Addon removido.')).toBeInTheDocument()
    expect(removeAddon).toHaveBeenCalledWith('org.exemplo.dois')
  })

  it('mostra falha de rede ao listar e ao agir', async () => {
    vi.mocked(fetchAddons).mockRejectedValueOnce(new Error('HTTP 500'))
    const { unmount } = render(<AddonsPanel backendReady={true} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 500')
    unmount()

    listed(addon)
    vi.mocked(removeAddon).mockRejectedValue('sem rede')
    render(<AddonsPanel backendReady={true} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Remover Addon Um' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('sem rede')
  })
})
