import { FlatpakNotice } from './FlatpakNotice'
import { DesktopUpdates } from './DesktopUpdates'
import { useState, useEffect, useCallback } from 'react'
import { getConfig, saveConfig } from '@/api/client'
import type { ConfigName } from '@/api/client'
import AuditPanel from './AuditPanel'
import SecretsPanel from './SecretsPanel'
import RuntimeSettingsForm from './RuntimeSettingsForm'
import ConfigListPanel from './ConfigListPanel'
import ConfigSyncNotice from './ConfigSyncNotice'
import type { ConfigItemKind } from '@/api/client'
import DeviceTokensPanel from './DeviceTokensPanel'
import AddonsPanel from './AddonsPanel'
import TrackingPanel from './TrackingPanel'
import LibraryTransferPanel from './LibraryTransferPanel'
import { useAppContext } from '@/context/AppContext'
import { MASK, MASK_HELP, validateFields } from '@/lib/configItems'
import { deferEffect } from '@/lib/deferEffect'
import { ADDON_LINK_EVENT, peekAddonLink, peekTvCode } from '@/lib/addonLink'
import { audioPreference, setAudioPreference } from '@/lib/addonPreferences'
import type { AudioPreference } from '@/lib/addonPreferences'

interface Props {
  backendReady: boolean
}

type Tab = 'epgs' | 'discovery_seeds' | 'logo_aliases' | 'historico' | 'ajustes' | 'geral' | 'fontes' | 'filtros' | 'bloqueados' | 'player' | 'desktop' | 'aparelhos' | 'addons' | 'biblioteca'

const TABS: { id: Tab; label: string; config?: ConfigName; format: 'json' | 'text' }[] = [
  { id: 'ajustes', label: 'Ajustes', format: 'json' },
  { id: 'historico', label: 'Histórico', format: 'text' },
  { id: 'geral', label: 'Pipeline', config: 'gui_settings', format: 'json' },
  { id: 'fontes', label: 'Fontes', config: 'sources', format: 'text' },
  { id: 'filtros', label: 'Filtros', config: 'filters', format: 'text' },
  { id: 'bloqueados', label: 'Hosts bloqueados', config: 'blocked_hosts', format: 'text' },
  { id: 'logo_aliases', label: 'Aliases de logo', format: 'text' },
  { id: 'epgs', label: 'EPGs', format: 'text' },
  { id: 'discovery_seeds', label: 'Descoberta', format: 'text' },
  { id: 'player', label: 'Player', format: 'text' },
  { id: 'desktop', label: 'Desktop', format: 'text' },
  { id: 'aparelhos', label: 'Aparelhos', format: 'text' },
  { id: 'addons', label: 'Addons', format: 'text' },
  { id: 'biblioteca', label: 'Biblioteca', format: 'text' },
]

const PLAYER_KEYS = {
  volume: 'iptv_volume',
  muted: 'iptv_muted',
  displayName: 'iptv_display_name',
}

/** Editor genérico para um arquivo de config (json ou texto cru). */
function ConfigEditor({ config, format, backendReady }: { config: ConfigName; format: 'json' | 'text'; backendReady: boolean }) {
  const [text, setText] = useState('')
  const [loaded, setLoaded] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    if (!backendReady) return
    setMsg(null)
    try {
      const res = await getConfig(config)
      if (res.ok) {
        const content = format === 'json'
          ? JSON.stringify(res.content ?? {}, null, 2)
          : String(res.content ?? '')
        setText(content)
        setLoaded(true)
        setDirty(false)
      } else {
        setMsg({ text: res.error ?? 'Falha ao ler config', ok: false })
      }
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : String(e), ok: false })
    }
  }, [config, format, backendReady])

  useEffect(() => deferEffect(load), [load])

  const save = useCallback(async () => {
    setSaving(true)
    setMsg(null)
    // Valida JSON localmente antes de enviar para feedback imediato.
    let payload: unknown = text
    if (format === 'json') {
      try {
        payload = JSON.parse(text)
        if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new Error('Esperado um objeto.')
      } catch (e) {
        setMsg({ text: `JSON inválido: ${e instanceof Error ? e.message : String(e)}`, ok: false })
        setSaving(false)
        return
      }
    }
    if (config === 'sources' || config === 'filters' || config === 'blocked_hosts') {
      for (const [i, line] of text.split(/\r?\n/).entries()) {
        const raw = line.trim()
        if (!raw || raw.startsWith('#')) continue
        const [name, url, group] = raw.split('|')
        const errors = validateFields(config, { name, url, group, host: raw.split('#')[0], pattern: raw })
        if (Object.keys(errors).length) {
          setMsg({ text: `Linha ${i + 1} · ${Object.values(errors)[0]}`, ok: false })
          setSaving(false)
          return
        }
      }
    }
    try {
      const res = await saveConfig(config, payload)
      if (res.ok) {
        setMsg({ text: `Salvo (${res.bytes} bytes). Backup .bak criado.`, ok: true })
        setDirty(false)
      } else {
        setMsg({ text: res.error ?? 'Falha ao salvar', ok: false })
      }
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : String(e), ok: false })
    } finally {
      setSaving(false)
    }
  }, [config, format, text])

  return (
    <div className="space-y-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <span className="text-[11px] text-ink-500">
          config/{config}.{format === 'json' ? 'json' : 'txt'} {dirty && <span className="text-amber-300">· não salvo</span>}
        </span>
        <div className="flex flex-wrap gap-2">
          <button onClick={() => void load()} className="btn-ghost text-xs" disabled={saving}>Recarregar{format === 'json' && ' JSON'}</button>
          <button
            onClick={() => void save()}
            disabled={saving || !dirty}
            className={`min-h-11 rounded-lg border px-3 py-1.5 text-xs font-bold transition ${
              dirty
                ? 'border-violet-400/30 bg-violet-400/15 text-violet-100 hover:bg-violet-400/25'
                : 'border-white/10 bg-white/[0.03] text-ink-500 cursor-not-allowed'
            }`}
          >
            {saving ? 'Salvando…' : format === 'json' ? 'Salvar JSON' : 'Salvar'}
          </button>
        </div>
      </div>

      {loaded ? (
        <textarea
          value={text}
          onChange={e => { setText(e.target.value); setDirty(true) }}
          spellCheck={false}
          className="h-[min(460px,calc(100dvh-300px))] min-h-[260px] w-full resize-none rounded-xl border border-white/10 bg-black/40 p-3 font-mono text-[12px] leading-relaxed text-ink-200 outline-none focus:border-violet-400/40"
        />
      ) : (
        <div className="skeleton h-[min(460px,calc(100dvh-300px))] min-h-[260px] w-full rounded-xl" aria-label="Carregando configuração" />
      )}

      {msg && (
        <div className={`rounded-lg border px-3 py-2 text-sm ${
          msg.ok ? 'border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-200' : 'border-red-400/20 bg-red-400/[0.06] text-red-300'
        }`}>
          {msg.text}
        </div>
      )}

      {format === 'text' && config === 'sources' && (
        <p className="text-[11px] text-ink-500">
          Formato por linha: <span className="font-mono text-ink-400">nome|url|grupo|notas</span>. Linhas com # são comentários.
          {text.includes(MASK) && ` ${MASK_HELP}`}
        </p>
      )}
    </div>
  )
}

/** ADD-11: contas de progresso e cópia da biblioteca. */
function LibraryTab({ backendReady }: { backendReady: boolean }) {
  const { syncNow } = useAppContext()
  return <div className="max-w-2xl space-y-8"><TrackingPanel backendReady={backendReady} /><LibraryTransferPanel onImported={() => void syncNow?.()} /></div>
}

function usePreferenceSearch() {
  const [query, setQuery] = useState('')
  const matches = (label: string) => label.toLowerCase().includes(query.trim().toLowerCase())
  const search = <input type="search" aria-label="Buscar preferência" placeholder="Buscar preferência"
    className="min-h-11 w-full rounded-lg border border-white/10 bg-black/40 px-3 text-sm"
    value={query} onChange={event => setQuery(event.target.value)} />
  return { search, matches }
}

function PlayerSettings() {
  const { search, matches } = usePreferenceSearch()
  const [volume, setVolume] = useState(() => Number(localStorage.getItem(PLAYER_KEYS.volume) ?? '1'))
  const [muted, setMuted] = useState(() => localStorage.getItem(PLAYER_KEYS.muted) === '1')
  const [name, setName] = useState(() => localStorage.getItem(PLAYER_KEYS.displayName) ?? '')
  const [audio, setAudio] = useState<AudioPreference>(audioPreference)

  const [saved, setSaved] = useState({ volume, muted, name, audio })
  const changes = [
    volume !== saved.volume && `Volume · ${Math.round(saved.volume * 100)}% → ${Math.round(volume * 100)}%`,
    muted !== saved.muted && `Mudo · ${saved.muted ? 'Sim' : 'Não'} → ${muted ? 'Sim' : 'Não'}`,
    name !== saved.name && `Nome · ${saved.name || 'Você'} → ${name || 'Você'}`,
    audio !== saved.audio && `Áudio · ${saved.audio || 'Indiferente'} → ${audio || 'Indiferente'}`,
  ].filter(Boolean)
  const save = () => {
    localStorage.setItem(PLAYER_KEYS.volume, String(volume))
    localStorage.setItem(PLAYER_KEYS.muted, muted ? '1' : '0')
    localStorage.setItem(PLAYER_KEYS.displayName, name)
    setAudioPreference(audio)
    setSaved({ volume, muted, name, audio })
  }

  return (
    <div className="max-w-md space-y-3">
      {search}
      <details open className="space-y-3 rounded-xl border border-white/10 p-3">
        <summary className="min-h-11 cursor-pointer text-sm">Player · preferências deste navegador</summary>
        <div hidden={!matches('volume padrão')}>
          <label className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-ink-500">
            Volume padrão · {Math.round(volume * 100)}%
          </label>
          <input aria-label="Volume padrão" type="range" min={0} max={1} step={0.05} value={volume}
            onChange={e => setVolume(Number(e.target.value))} className="w-full accent-violet-500" />
          <button className="btn-ghost" disabled={volume === 1} onClick={() => setVolume(1)}>Restaurar volume</button>
        </div>
        <div hidden={!matches('iniciar mudo som')}>
          <label className="flex min-h-11 items-center gap-2.5 text-sm text-ink-200">
            <input type="checkbox" checked={muted} onChange={e => setMuted(e.target.checked)} className="accent-violet-500" />
            Iniciar mudo
          </label>
          <button className="btn-ghost" disabled={!muted} onClick={() => setMuted(false)}>Restaurar som</button>
        </div>
        <div hidden={!matches('nome de exibição')}>
          <label htmlFor="player-display-name" className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-ink-500">Nome de exibição</label>
          <input id="player-display-name" maxLength={64} value={name} onChange={e => setName(e.target.value)} placeholder="Você"
            className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-ink-200 outline-none focus:border-violet-400/40" />
          <button className="btn-ghost" disabled={!name} onClick={() => setName('')}>Restaurar nome</button>
        </div>
        <div hidden={!matches('áudio preferido nos addons dublado legendado')}>
          <label htmlFor="addon-audio" className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-ink-500">Áudio preferido nos addons</label>
          <select id="addon-audio" value={audio} onChange={e => setAudio(e.target.value as AudioPreference)}
            className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-ink-200 outline-none focus:border-violet-400/40 touch:min-h-11">
            <option value="">Indiferente</option>
            <option value="dub">Dublado</option>
            <option value="leg">Legendado</option>
          </select>
          <button className="btn-ghost" disabled={!audio} onClick={() => setAudio('')}>Restaurar áudio</button>
          <p className="mt-1 text-[11px] text-ink-500">Na mesma qualidade, os streams com esse áudio vêm primeiro (dual áudio serve aos dois).</p>
        </div>
      </details>
      {changes.length > 0 && <ul aria-label="Alterações pendentes" className="text-sm text-violet-100">
        {changes.map(change => <li key={String(change)}>{change}</li>)}
      </ul>}
      <button className="btn-ghost" disabled={!changes.length} onClick={save}>Salvar preferências</button>
      <p className="text-[11px] text-ink-500">Preferências do player ficam no navegador (localStorage), aplicadas na próxima reprodução.</p>
    </div>
  )
}

function DesktopSettings() {
  const { search, matches } = usePreferenceSearch()
  const bridge = window.electron
  const [draft, setDraft] = useState<boolean | null>(null)
  const [preferences, setPreferences] = useState<{ minimizeToTray: boolean; trayAvailable: boolean; flatpak?: boolean } | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!bridge) return
    void bridge.getWindowPreferences().then(
      setPreferences,
      () => setError('Não foi possível carregar as preferências da janela.'),
    )
  }, [bridge])

  if (!bridge) {
    return (
      <p className="max-w-xl text-sm leading-relaxed text-ink-500">
        Esta preferência fica disponível apenas no aplicativo desktop. No navegador, fechar a aba encerra esta sessão.
      </p>
    )
  }

  const updateMinimizeToTray = async (enabled: boolean) => {
    setSaving(true)
    setError(null)
    try {
      setPreferences(await bridge.setMinimizeToTray(enabled))
      setDraft(null)
    } catch {
      setError('Não foi possível salvar a preferência. Tente novamente.')
    } finally {
      setSaving(false)
    }
  }

  if (!preferences) {
    // Falha ao ler as preferências não pode virar esqueleto eterno.
    if (error) return <p className="text-xs text-red-300">{error}</p>
    return <div className="skeleton h-28 max-w-xl rounded-xl" aria-label="Carregando preferências do desktop" />
  }

  const enabled = draft ?? preferences.minimizeToTray
  return (
    <div className="max-w-xl space-y-3">
      {search}
      <div hidden={!matches('atualizações versão desktop')}><DesktopUpdates /></div>
      {preferences.flatpak && <FlatpakNotice hidden={!matches('flatpak sandbox mpv bandeja vpn docker kodi atualizações desktop')} />}
      <details open hidden={!matches('janela minimizar para a bandeja desktop')} className="rounded-xl border border-white/10 bg-white/[0.025] p-4">
        <summary className="min-h-11 cursor-pointer text-sm">Janela · preferência local do Desktop</summary>
        <div className="flex items-start justify-between gap-5">
          <div>
            <h3 className="text-sm font-black text-ink-100">Minimizar para a bandeja</h3>
            <p className="mt-1 max-w-md text-xs leading-relaxed text-ink-500">
              Ao minimizar ou fechar a janela, o Hub continua em execução no ícone da bandeja. Clique nele para reabrir o app.
            </p>
          </div>
          <label className={`relative mt-0.5 inline-flex h-11 w-12 flex-shrink-0 items-center rounded-full transition ${
            enabled ? 'bg-violet-500' : 'bg-white/10'
          } ${preferences.trayAvailable ? 'cursor-pointer' : 'cursor-not-allowed opacity-50'}`}>
            <input
              type="checkbox"
              className="sr-only"
              checked={enabled}
              disabled={!preferences.trayAvailable || saving}
              onChange={event => setDraft(event.target.checked)}
              aria-label="Minimizar para a bandeja do sistema"
            />
            <span className={`h-5 w-5 rounded-full bg-white shadow transition-transform ${enabled ? 'translate-x-6' : 'translate-x-1'}`} />
          </label>
        </div>
        {preferences.trayAvailable && <div className="flex flex-wrap items-center gap-2 text-xs">
          <button className="btn-ghost" disabled={saving || !enabled} onClick={() => setDraft(false)}>Restaurar padrão</button>
          {enabled !== preferences.minimizeToTray && <>
            <span>Desktop · {enabled ? 'Desligado → Ligado' : 'Ligado → Desligado'}</span>
            <button className="btn-ghost" disabled={saving} onClick={() => void updateMinimizeToTray(enabled)}>Salvar preferência</button>
          </>}
        </div>}
        {!preferences.trayAvailable && (
          <p className="mt-3 rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-xs text-amber-200">
            A bandeja do sistema não está disponível neste ambiente; a opção não pode ser ativada.
          </p>
        )}
      </details>
      {error && <p className="text-xs text-red-300">{error}</p>}
    </div>
  )
}

const SCHEDULES = [['sources', 'Todo run'], ['vod_sources', 'Semanal (Cinema)']] as const

/** As duas agendas de coleta; a fonte nova vai para o arquivo da lista aberta. */
function SourcesTab({ backendReady }: { backendReady: boolean }) {
  const [kind, setKind] = useState<'sources' | 'vod_sources'>('sources')
  return (
    <div className="space-y-4">
      <div role="group" aria-label="Agenda de coleta" className="flex flex-wrap gap-2">
        {SCHEDULES.map(([id, label]) => (
          <button key={id} type="button" aria-pressed={kind === id} onClick={() => setKind(id)}
            className={`min-h-11 rounded-lg border px-4 text-sm font-bold transition ${kind === id
              ? 'border-violet-400/40 bg-violet-400/15 text-violet-100' : 'border-white/10 text-ink-400 hover:text-ink-100'}`}>
            {label}
          </button>
        ))}
      </div>
      {kind === 'sources'
        ? <ConfigItemsTab kind="sources" backendReady={backendReady} />
        : <ConfigListPanel key={kind} kind={kind} backendReady={backendReady} />}
    </div>
  )
}

/** Lista de itens por padrão; o editor de texto fica como modo avançado. */
function ConfigItemsTab({ kind, backendReady }: { kind: Extract<ConfigItemKind, 'sources' | 'filters' | 'blocked_hosts'>; backendReady: boolean }) {
  const [raw, setRaw] = useState(false)
  return (
    <div className="space-y-4">
      {raw
        ? <ConfigEditor config={kind} format="text" backendReady={backendReady} />
        : <ConfigListPanel kind={kind} backendReady={backendReady} />}
      <div className="border-t border-white/5 pt-3">
        <button type="button" onClick={() => setRaw(value => !value)} className="btn-ghost min-h-11 text-xs">
          {raw ? 'Voltar para a lista' : 'Editar como texto (avançado)'}
        </button>
      </div>
    </div>
  )
}

export default function SettingsPanel({ backendReady }: Props) {
  // Link de addon ou código da TV recebido abre direto na aba Addons.
  const [tab, setTab] = useState<Tab>(() => (peekAddonLink() || peekTvCode() ? 'addons' : 'ajustes'))
  useEffect(() => {
    const open = () => setTab('addons')
    window.addEventListener(ADDON_LINK_EVENT, open)
    return () => window.removeEventListener(ADDON_LINK_EVENT, open)
  }, [])
  const current = TABS.find(t => t.id === tab)!

  return (
    <section className="mx-[var(--page-pad)] my-5 space-y-5 desktop:my-7">
      <header>
        <h1 className="text-xl font-black tracking-tight text-ink-50">Configurações</h1>
        <p className="text-sm text-ink-500">Ajustes do pipeline, fontes, filtros e hosts bloqueados. Consulte o histórico para conferir as alterações.</p>
      </header>
      <ConfigSyncNotice backendReady={backendReady} />

      <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 shadow-card backdrop-blur-2xl">
        <div className="flex flex-wrap items-center gap-0.5 border-b border-white/8 px-3 pt-2">
          {TABS.map(t => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`flex min-h-11 flex-shrink-0 items-center rounded-t-lg px-3 py-2 text-[11px] font-bold uppercase tracking-wider transition ${
                tab === t.id ? 'border-b-2 border-violet-400 text-violet-100' : 'text-ink-500 hover:text-ink-300'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div className="min-w-0 p-3 [overflow-wrap:anywhere] sm:p-4 [&_button]:min-h-11 [&_button]:min-w-11 [&_input:not([type=checkbox])]:min-h-11 [&_select]:min-h-11">
          {tab === 'ajustes'
            ? <div className="space-y-4">
              <SecretsPanel backendReady={backendReady} />
              <RuntimeSettingsForm backendReady={backendReady} />
            </div>
            : tab === 'geral'
            ? <div className="space-y-4">
                <RuntimeSettingsForm backendReady={backendReady} />
                <details>
                  <summary className="min-h-11 cursor-pointer text-sm">Configuração avançada (JSON)</summary>
                  <ConfigEditor config="gui_settings" format="json" backendReady={backendReady} />
                </details>
              </div>
            : tab === 'epgs' || tab === 'logo_aliases' || tab === 'discovery_seeds'
            ? <ConfigListPanel key={tab} kind={tab} backendReady={backendReady} />
            : tab === 'historico'
            ? <AuditPanel backendReady={backendReady} />
            : tab === 'player'
            ? <PlayerSettings />
            : tab === 'desktop'
              ? <DesktopSettings />
              : tab === 'aparelhos'
                ? <DeviceTokensPanel backendReady={backendReady} />
                : tab === 'addons'
                ? <AddonsPanel backendReady={backendReady} />
                : tab === 'biblioteca'
                ? <LibraryTab backendReady={backendReady} />
                : tab === 'fontes'
                  ? <SourcesTab backendReady={backendReady} />
                : current.config === 'sources' || current.config === 'filters' || current.config === 'blocked_hosts'
                  ? <ConfigItemsTab key={current.config} kind={current.config} backendReady={backendReady} />
                  : null}
        </div>
      </div>
    </section>
  )
}
