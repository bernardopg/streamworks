import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import KodiPanel from './KodiPanel'
import { apiKodiInstallAddon, apiKodiInstallInputstreams, apiKodiSetup, fetchKodiStatus } from '@/api/client'
import type { KodiStatus } from '@/types'

vi.mock('@/api/client', () => ({
  fetchKodiStatus: vi.fn(),
  apiKodiSetup: vi.fn(),
  apiKodiInstallAddon: vi.fn(),
  apiKodiInstallInputstreams: vi.fn(),
}))

const kodiStatus: KodiStatus = {
  kodi_binary: '/usr/bin/kodi',
  pvr_iptvsimple: 'missing',
  checked_addon_dirs: [],
  missing_inputstreams: ['inputstream.adaptive'],
  settings_file: '/tmp/settings.xml',
  settings_exists: false,
  default_playlist: '/tmp/list.m3u',
  default_playlist_exists: true,
}

describe('KodiPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(fetchKodiStatus).mockResolvedValue({ ok: true, kodi: kodiStatus })
    vi.mocked(apiKodiSetup).mockResolvedValue({
      ok: true,
      message: 'Kodi configurado',
      kodi: { ...kodiStatus, pvr_iptvsimple: 'installed', missing_inputstreams: [] },
    })
  })

  it('renderiza status do Kodi e envia opções de setup', async () => {
    const user = userEvent.setup()

    render(<KodiPanel backendReady={true} />)

    await waitFor(() => expect(screen.getByText('kodi instalado')).toBeInTheDocument())
    expect(screen.getByText('pvr.iptvsimple ausente')).toBeInTheDocument()
    expect(screen.getByText('inputstream.adaptive')).toBeInTheDocument()

    await user.click(screen.getByLabelText(/usar playlist via streamworks http/i))
    await user.type(screen.getByPlaceholderText(/url do epg/i), 'http://epg.test/guide.xml')
    await user.click(screen.getByRole('button', { name: /configurar e abrir kodi/i }))

    expect(apiKodiSetup).toHaveBeenCalledWith({
      remote: true,
      epg_url: 'http://epg.test/guide.xml',
    })
    await waitFor(() => expect(screen.getByText(/kodi configurado/i)).toBeInTheDocument())
    expect(screen.getByText('pvr.iptvsimple ok')).toBeInTheDocument()
  })

  it('mantém ações desabilitadas enquanto backend não está pronto', () => {
    render(<KodiPanel backendReady={false} />)

    expect(screen.getByRole('button', { name: /configurar e abrir kodi/i })).toBeDisabled()
    expect(fetchKodiStatus).not.toHaveBeenCalled()
  })

  it('instala addon e inputstreams, mostra falha e atualiza status', async () => {
    const user = userEvent.setup()
    vi.mocked(apiKodiInstallAddon).mockResolvedValue({ ok: false, message: 'sem build' })
    vi.mocked(apiKodiInstallInputstreams).mockRejectedValue(new Error('offline'))
    render(<KodiPanel backendReady={true} />)
    await screen.findByText('kodi instalado')

    await user.click(screen.getByRole('button', { name: /Instalar pvr.iptvsimple/ }))
    expect(await screen.findByText(/sem build/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Instalar Inputstreams/ }))
    expect(await screen.findByText(/offline/)).toBeInTheDocument()

    vi.mocked(fetchKodiStatus).mockResolvedValueOnce({ ok: true, kodi: { ...kodiStatus, kodi_binary: null } as unknown as KodiStatus })
    await user.click(screen.getByRole('button', { name: 'atualizar status' }))
    expect(await screen.findByText('kodi não encontrado')).toBeInTheDocument()
    vi.mocked(fetchKodiStatus).mockRejectedValueOnce(new Error('caiu'))
    await user.click(screen.getByRole('button', { name: 'atualizar status' }))
  })
})
