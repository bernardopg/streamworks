import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { fetchKodiStatus } from '@/api/client'
import KodiPanel from './KodiPanel'
import SettingsPanel from './SettingsPanel'

vi.mock('@/api/client', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/client')>(),
  fetchKodiStatus: vi.fn(),
}))

const desktop = (preferences: Promise<unknown>) => {
  window.electron = { getWindowPreferences: () => preferences } as unknown as Window['electron']
}

beforeEach(() => {
  vi.mocked(fetchKodiStatus).mockResolvedValue({ ok: true, kodi: { kodi_binary: null } } as never)
})
afterEach(() => { window.electron = undefined })

it('Configurações explica o que o sandbox não alcança', async () => {
  desktop(Promise.resolve({ minimizeToTray: false, trayAvailable: false, flatpak: true }))
  render(<SettingsPanel backendReady={false} />)
  await userEvent.click(screen.getByRole('button', { name: 'Desktop' }))
  const notice = await screen.findByRole('region', { name: 'Limites do Flatpak' })
  for (const limit of ['mpv externo', 'VPN', 'Docker e agendamentos', 'Kodi', 'Bandeja', 'não se atualiza sozinho']) {
    expect(notice).toHaveTextContent(limit)
  }
})

it('Kodi fica sem ações no Flatpak', async () => {
  desktop(Promise.resolve({ minimizeToTray: false, trayAvailable: false, flatpak: true }))
  render(<KodiPanel backendReady />)
  expect(await screen.findByText(/não alcança o Kodi do sistema/)).toBeInTheDocument()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})

it.each([
  ['fora do Flatpak', () => Promise.resolve({ minimizeToTray: false, trayAvailable: true })],
  ['com a ponte em falha', () => Promise.reject(new Error('sem ponte'))],
])('Kodi mantém as ações %s', async (_name, preferences) => {
  desktop(preferences())
  render(<KodiPanel backendReady />)
  await waitFor(() => expect(screen.getByText('kodi não encontrado')).toBeInTheDocument())
  expect(screen.getAllByRole('button').length).toBeGreaterThan(0)
  expect(screen.queryByText(/não alcança o Kodi/)).not.toBeInTheDocument()
})
