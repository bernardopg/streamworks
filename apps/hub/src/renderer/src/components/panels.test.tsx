import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppContext } from '@/context/AppContext'
import type { Channel } from '@/types'

// Mock do api client — painéis chamam fetchStats/getConfig.
vi.mock('@/api/client', () => ({
  fetchStats: vi.fn().mockResolvedValue({
    ok: true,
    generated: true,
    stats: {
      today: '2026-05-29',
      metrics: {
        sources_total: 587, raw_files: 0, merged_entries: 1000,
        normalized_entries: 900, validated_entries: 400, checked_entries: 900,
        profiles_total: 5, qos_recommendations: 0, qos_excellent: 30815,
        predicted_high_risk: 2, predicted_at_risk: 1,
        live_streams: 0, live_channels: 10, live_programs_now: 0,
        vault_resting: 20759, vault_rescued: 76,
      },
      history: [
        { date: '2026-05-28', success_rate: 47.4, valid: 400, total: 900, merged: 1000 },
        { date: '2026-05-29', success_rate: 50.0, valid: 450, total: 900, merged: 1000 },
      ],
      performance: {
        status: 'degraded', quality_score: 90,
        baseline: { runs: 7 },
        vs_previous: { valid_delta_pct: -4.5 },
        vs_baseline: { valid_delta_pct: -9.2, success_rate_delta_pp: -5.1 },
        alerts: [{ level: 'warning', code: 'functional_drop', message: 'streams abaixo da mediana' }],
      },
      source_health: {
        fetch_ok: 580, fetch_total: 587, fetch_failed: 7, discovered: 450,
        regressions: [{ source: 'br-regression', valid: 20, total: 100, valid_delta: -80, rate_delta_pp: -60 }],
      },
      stage_durations_seconds: { validate: 120.5, logos: 30.2 },
    },
    latest_validation: {
      total_checked: 900, valid: 450,
      source_ranking: [{ source: 'br-test', valid: 100, total: 200, success_rate: 50 }],
    },
  }),
  getConfig: vi.fn().mockResolvedValue({ ok: true, name: 'filters', format: 'text', content: 'padrao1\n' }),
  getConfigItems: vi.fn().mockResolvedValue({
    ok: true, kind: 'filters', file: 'filters.txt', states: ['active', 'disabled'],
    counts: { active: 1, disabled: 0 }, total: 1, modified_at: '',
    items: [{ id: 'padrao1', line: 1, state: 'active', reason: '', state_date: '', auto: false, updated_at: '', updated_by: '', pattern: 'padrao1' }],
  }),
  applyConfigItem: vi.fn().mockResolvedValue({ ok: true }),
  getConfigSync: vi.fn().mockResolvedValue({ ok: true, enabled: false, pending: 0, rejected: [] }),
  saveConfig: vi.fn().mockResolvedValue({ ok: true, name: 'filters', bytes: 10 }),
  getSecrets: vi.fn().mockResolvedValue([]),
  getRuntimeSettings: vi.fn().mockResolvedValue({
    ok: true,
    settings: [
      { key: 'IPTV_PRESET_WORKERS', group: 'Validação', label: 'Workers do preset', help: '', kind: 'int', minimum: 1, maximum: 256, choices: [] },
      { key: 'IPTV_LOGO_SCAN', group: 'Logos', label: 'Varredura de logos', help: '', kind: 'bool', minimum: null, maximum: null, choices: [] },
      { key: 'IPTV_FULL_GATE_MODE', group: 'Qualidade', label: 'Modo do full gate', help: '', kind: 'choice', minimum: null, maximum: null, choices: ['enforcing', 'audit'] },
    ],
    values: { IPTV_FULL_GATE_MODE: 'audit' },
    base: { IPTV_PRESET_WORKERS: '56', IPTV_LOGO_SCAN: '1' },
  }),
  saveRuntimeSettings: vi.fn().mockImplementation(async (env: Record<string, string>) => ({ ok: true, env })),
}))

import StatsPanel from './StatsPanel'
import DebugPanel from './DebugPanel'
import SettingsPanel from './SettingsPanel'
import { getConfig, saveConfig, saveRuntimeSettings } from '@/api/client'
import ProfilePanel from './ProfilePanel'

const sampleChannel: Channel = {
  id: 'c1', title: 'ESPN HD', url: 'http://x/y.m3u8', logo: '',
  group: 'Esportes', source: 'br-test', quality: 'HD', tvg_id: 'espn',
}

function withContext(node: React.ReactNode, overrides = {}) {
  const value = {
    favorites: [sampleChannel],
    isFavorite: () => true,
    toggleFavorite: vi.fn(),
    history: [sampleChannel],
    pushHistory: vi.fn(),
    removeHistory: vi.fn(),
    clearHistory: vi.fn(),
    nowPlaying: null,
    mpvAvailable: true,
    ...overrides,
  }
  return render(<AppContext.Provider value={value}>{node}</AppContext.Provider>)
}

beforeEach(() => {
  // @ts-expect-error — mock parcial do bridge electron.
  window.electron = undefined
})

describe('StatsPanel', () => {
  it('monta e renderiza métricas do backend', async () => {
    render(<StatsPanel backendReady={true} />)
    expect(screen.getByText('Estatísticas')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('587')).toBeInTheDocument()) // sources_total
    expect(screen.getByText('Catálogo degradado')).toBeInTheDocument()
    expect(screen.getByText('br-regression')).toBeInTheDocument()
    expect(screen.getByText('validate')).toBeInTheDocument()
    expect(screen.getByText(/Ranking de fontes/i)).toBeInTheDocument()
    expect(screen.getByText('20.759')).toBeInTheDocument()
    expect(screen.getByText(/76 resgatados de fontes aposentadas/)).toBeInTheDocument()
  })

  it('formata números e decimais em pt-BR', async () => {
    render(<StatsPanel backendReady={true} />)
    // Valor numérico cru no card ganha separador de milhar (antes: "30815").
    await waitFor(() => expect(screen.getByText('30.815')).toBeInTheDocument())
    expect(screen.getByText('último: 50,0%')).toBeInTheDocument()
    expect(screen.getByText('120,5 segundos')).toBeInTheDocument()
  })
})

describe('DebugPanel', () => {
  it('monta mesmo sem ponte IPC (window.electron undefined)', () => {
    render(<DebugPanel />)
    expect(screen.getByText(/Debug · Logs/i)).toBeInTheDocument()
    expect(screen.getByText(/Ponte IPC indisponível/i)).toBeInTheDocument()
  })
})

describe('SettingsPanel', () => {
  it('link de addon pendente abre direto na aba Addons', async () => {
    sessionStorage.setItem('streamworks.pendingAddonUrl', 'https://addon.exemplo.invalid/manifest.json')
    const { unmount } = render(<SettingsPanel backendReady={false} />)
    expect(screen.getByText(/não distribui nem recomenda addons/)).toBeInTheDocument()
    unmount()
    sessionStorage.clear()
    render(<SettingsPanel backendReady={false} />)
    expect(screen.queryByText(/não distribui nem recomenda addons/)).not.toBeInTheDocument()
    act(() => { window.dispatchEvent(new Event('streamworks:addon-link')) })
    expect(screen.getByText(/não distribui nem recomenda addons/)).toBeInTheDocument()
  })

  it('a aba Biblioteca traz as contas e a cópia', async () => {
    render(<SettingsPanel backendReady={false} />)
    await userEvent.click(screen.getByRole('button', { name: 'Biblioteca' }))
    expect(screen.getByRole('heading', { name: 'Trakt e SIMKL' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Exportar biblioteca' })).toBeInTheDocument()
  })

  it('monta com abas e carrega config de texto', async () => {
    render(<SettingsPanel backendReady={true} />)
    expect(screen.getByText('Configurações')).toBeInTheDocument()
    expect(screen.getByText('Pipeline')).toBeInTheDocument()
    expect(screen.getByText('Fontes')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Filtros' }))
    // A lista de itens é o padrão; o texto cru fica como modo avançado.
    expect(await screen.findByText('padrao1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar filtro' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Editar como texto (avançado)' }))
    await waitFor(() => expect(screen.getByRole('textbox')).not.toBeDisabled())
    await user.click(screen.getByRole('button', { name: 'Voltar para a lista' }))
    expect(await screen.findByText('padrao1')).toBeInTheDocument()
  })

  it('ajustes do pipeline: valida limites, restaura e salva só overrides', async () => {
    const user = userEvent.setup()
    vi.mocked(saveRuntimeSettings).mockClear()
    render(<SettingsPanel backendReady={true} />)
    const workers = await screen.findByLabelText(/Workers do preset/)
    expect(workers).toHaveAttribute('placeholder', '.env ou compose: 56')
    expect(screen.getByRole('switch', { name: /Varredura de logos/ })).toBeChecked()
    const save = screen.getByRole('button', { name: 'Salvar' })
    expect(save).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Restaurar' }))  // IPTV_FULL_GATE_MODE
    expect(screen.queryByRole('button', { name: 'Restaurar' })).toBeNull()

    await user.type(workers, '999')
    expect(screen.getByText('máximo 256')).toBeInTheDocument()
    expect(save).toBeDisabled()
    await user.clear(workers)
    await user.type(workers, '48')
    await user.click(screen.getByRole('switch', { name: /Varredura de logos/ }))
    expect(screen.getAllByRole('button', { name: 'Restaurar' })).toHaveLength(2)
    await user.click(save)

    expect(saveRuntimeSettings).toHaveBeenCalledWith({ IPTV_PRESET_WORKERS: '48', IPTV_LOGO_SCAN: '0' })
    expect(await screen.findByText(/Salvo\. Vale a partir do próximo run/)).toBeInTheDocument()
  })

  it('permite configurar minimizar para a bandeja no desktop', async () => {
    const user = userEvent.setup()
    const setMinimizeToTray = vi.fn().mockResolvedValue({ minimizeToTray: true, trayAvailable: true })
    window.electron = {
      getWindowPreferences: vi.fn().mockResolvedValue({ minimizeToTray: false, trayAvailable: true }),
      setMinimizeToTray,
    } as Window['electron']

    render(<SettingsPanel backendReady={true} />)
    await user.click(screen.getByRole('button', { name: 'Desktop' }))
    const toggle = await screen.findByRole('checkbox', { name: /minimizar para a bandeja/i })

    expect(toggle).not.toBeChecked()
    await user.click(toggle)
    expect(setMinimizeToTray).not.toHaveBeenCalled()
    await user.click(screen.getByText('Salvar preferência'))
    expect(setMinimizeToTray).toHaveBeenCalledWith(true)
  })
})

describe('SettingsPanel — editor e preferências locais', () => {
  it('edita JSON: recusa inválido, salva válido, mostra erros e recarrega', async () => {
    const user = userEvent.setup()
    vi.mocked(getConfig).mockResolvedValue({ ok: true, name: 'gui_settings', format: 'json', content: { a: 1 } })
    render(<SettingsPanel backendReady={true} />)
    await user.click(screen.getByRole('button', { name: 'Pipeline' }))
    expect(await screen.findByLabelText(/Workers do preset/)).toBeInTheDocument()
    await user.click(screen.getByText('Configuração avançada (JSON)'))
    const editor = await screen.findByRole('textbox')
    await waitFor(() => expect((editor as HTMLTextAreaElement).value).toContain('"a": 1'))

    fireEvent.change(editor, { target: { value: '{quebrado' } })
    expect(screen.getByText('· não salvo')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Salvar JSON' }))
    expect(await screen.findByText(/JSON inválido/)).toBeInTheDocument()

    fireEvent.change(editor, { target: { value: '{"a": 2}' } })
    vi.mocked(saveConfig).mockResolvedValueOnce({ ok: true, bytes: 8 })
    await user.click(screen.getByRole('button', { name: 'Salvar JSON' }))
    expect(await screen.findByText(/Salvo \(8 bytes\)/)).toBeInTheDocument()
    expect(saveConfig).toHaveBeenLastCalledWith('gui_settings', { a: 2 })

    fireEvent.change(editor, { target: { value: '{"a": 3}' } })
    vi.mocked(saveConfig).mockResolvedValueOnce({ ok: false, error: 'recusado' })
    await user.click(screen.getByRole('button', { name: 'Salvar JSON' }))
    expect(await screen.findByText('recusado')).toBeInTheDocument()

    vi.mocked(saveConfig).mockRejectedValueOnce(new Error('offline'))
    await user.click(screen.getByRole('button', { name: 'Salvar JSON' }))
    expect(await screen.findByText('offline')).toBeInTheDocument()

    vi.mocked(getConfig).mockResolvedValueOnce({ ok: false, error: 'sem permissão' })
    await user.click(screen.getByRole('button', { name: 'Recarregar JSON' }))
    expect(await screen.findByText('sem permissão')).toBeInTheDocument()
    vi.mocked(getConfig).mockRejectedValueOnce(new Error('caiu'))
    await user.click(screen.getByRole('button', { name: 'Recarregar JSON' }))
    expect(await screen.findByText('caiu')).toBeInTheDocument()
  })

  it('mostra dica de formato em Fontes e preferências do player persistem', async () => {
    const user = userEvent.setup()
    vi.mocked(getConfig).mockResolvedValue({ ok: true, name: 'sources', format: 'text', content: 'a|b' })
    render(<SettingsPanel backendReady={true} />)
    await user.click(screen.getByRole('button', { name: 'Fontes' }))
    await user.click(await screen.findByRole('button', { name: 'Editar como texto (avançado)' }))
    expect(await screen.findByText(/nome\|url\|grupo\|notas/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Player' }))
    await user.click(screen.getByRole('checkbox', { name: 'Iniciar mudo' }))
    expect(localStorage.getItem('iptv_muted')).not.toBe('1')
    await user.type(screen.getByPlaceholderText('Você'), 'Ana')

    fireEvent.change(screen.getByRole('slider'), { target: { value: '0.5' } })
    expect(screen.getByLabelText('Alterações pendentes')).toHaveTextContent('100% → 50%')
    await user.click(screen.getByText('Salvar preferências'))
    expect(localStorage.getItem('iptv_muted')).toBe('1')
    expect(localStorage.getItem('iptv_display_name')).toBe('Ana')
    expect(localStorage.getItem('iptv_volume')).toBe('0.5')
  })

  it('desktop: sem bridge explica, bandeja indisponível e falhas', async () => {
    const user = userEvent.setup()
    window.electron = undefined
    const { unmount } = render(<SettingsPanel backendReady={true} />)
    await user.click(screen.getByRole('button', { name: 'Desktop' }))
    expect(screen.getByText(/apenas no aplicativo desktop/)).toBeInTheDocument()
    unmount()

    window.electron = {
      getWindowPreferences: vi.fn().mockResolvedValue({ minimizeToTray: false, trayAvailable: false }),
      setMinimizeToTray: vi.fn().mockRejectedValue(new Error('x')),
    } as Window['electron']
    const second = render(<SettingsPanel backendReady={true} />)
    await user.click(screen.getByRole('button', { name: 'Desktop' }))
    expect(await screen.findByText(/bandeja do sistema não está disponível/)).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Limites do Flatpak' })).not.toBeInTheDocument()
    second.unmount()

    window.electron = {
      getWindowPreferences: vi.fn().mockResolvedValue({ minimizeToTray: false, trayAvailable: true }),
      setMinimizeToTray: vi.fn().mockRejectedValue(new Error('x')),
    } as Window['electron']
    const third = render(<SettingsPanel backendReady={true} />)
    await user.click(screen.getByRole('button', { name: 'Desktop' }))
    await user.click(await screen.findByRole('checkbox', { name: /minimizar para a bandeja/i }))
    await user.click(screen.getByText('Salvar preferência'))
    expect(await screen.findByText(/Não foi possível salvar/)).toBeInTheDocument()
    third.unmount()

    window.electron = {
      getWindowPreferences: vi.fn().mockRejectedValue(new Error('x')),
      setMinimizeToTray: vi.fn(),
    } as Window['electron']
    render(<SettingsPanel backendReady={true} />)
    await user.click(screen.getByRole('button', { name: 'Desktop' }))
    expect(await screen.findByText(/Não foi possível carregar/)).toBeInTheDocument()
    window.electron = undefined
  })
})

describe('ProfilePanel', () => {
  it('monta e agrega favoritos/histórico do contexto', () => {
    withContext(<ProfilePanel />)
    // "Favoritos" aparece em mais de um lugar (StatTile + seção backup).
    expect(screen.getAllByText(/Favoritos/i).length).toBeGreaterThan(0)
    // gosto computado: grupo "Esportes" aparece no pill + na linha do histórico
    expect(screen.getAllByText(/Esportes/i).length).toBeGreaterThan(0)
  })
})

it('busca controles locais e restaura o volume antes de gravar', async () => {
  const user = userEvent.setup()
  localStorage.setItem('iptv_volume', '0.25')
  render(<SettingsPanel backendReady={false} />)
  await user.click(screen.getByText('Player'))
  await user.type(screen.getByRole('searchbox'), 'volume')
  expect(screen.queryByRole('checkbox')).toBeNull()
  await user.click(screen.getByText('Restaurar volume'))
  expect(localStorage.getItem('iptv_volume')).toBe('0.25')
  await user.click(screen.getByText('Salvar preferências'))
  expect(localStorage.getItem('iptv_volume')).toBe('1')
})

it('recusa linha inválida antes de enviar o texto avançado', async () => {
  const user = userEvent.setup()
  vi.mocked(saveConfig).mockClear()
  render(<SettingsPanel backendReady />)
  await user.click(screen.getByText('Filtros'))
  await user.click(screen.getByText('Editar como texto (avançado)'))
  fireEvent.change(await screen.findByRole('textbox'), { target: { value: '# título\n(' } })
  await user.click(screen.getByRole('button', { name: 'Salvar' }))
  expect(screen.getByText(/Linha 2/)).toHaveTextContent('Expressão inválida')
  expect(saveConfig).not.toHaveBeenCalled()
})

it.each([['Aliases de logo', 'alias'], ['EPGs', 'guia'], ['Descoberta', 'seed']])('abre %s no editor estruturado', async (tab, label) => {
  const user = userEvent.setup()
  render(<SettingsPanel backendReady />)
  await user.click(screen.getByText(tab))
  await user.click(await screen.findByText(`Adicionar ${label}`))
  expect(screen.getByRole('dialog')).toBeInTheDocument()
  if (label === 'seed') expect(screen.getByLabelText('Modo')).toBeInTheDocument()
})
