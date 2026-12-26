import { DesktopUpdates } from './DesktopUpdates'
import { useState, useEffect, useCallback } from 'react'
import { getConfig, saveConfig } from '@/api/client'
import type { ConfigName } from '@/api/client'
import AuditPanel from './AuditPanel'
import SecretsPanel from './SecretsPanel'
import RuntimeSettingsForm from './RuntimeSettingsForm'
import ConfigListPanel from './ConfigListPanel'
import type { ConfigItemKind } from '@/api/client'
import DeviceTokensPanel from './DeviceTokensPanel'
import AddonsPanel from './AddonsPanel'
import { deferEffect } from '@/lib/deferEffect'
import { ADDON_LINK_EVENT, peekAddonLink } from '@/lib/addonLink'
import { audioPreference, setAudioPreference } from '@/lib/addonPreferences'
import type { AudioPreference } from '@/lib/addonPreferences'

interface Props {
  backendReady: boolean
}

type Tab = 'historico' | 'ajustes' | 'geral' | 'fontes' | 'filtros' | 'bloqueados' | 'player' | 'desktop' | 'aparelhos' | 'addons'

const TABS: { id: Tab; label: string; config?: ConfigName; format: 'json' | 'text' }[] = [
  { id: 'ajustes', label: 'Ajustes', format: 'json' },
  { id: 'historico', label: 'Histórico', format: 'text' },
  { id: 'geral', label: 'Pipeline', config: 'gui_settings', format: 'json' },
  { id: 'fontes', label: 'Fontes', config: 'sources', format: 'text' },
  { id: 'filtros', label: 'Filtros', config: 'filters', format: 'text' },
  { id: 'bloqueados', label: 'Hosts bloqueados', config: 'blocked_hosts', format: 'text' },
  { id: 'player', label: 'Player', format: 'text' },
  { id: 'desktop', label: 'Desktop', format: 'text' },
  { id: 'aparelhos', label: 'Aparelhos', format: 'text' },
  { id: 'addons', label: 'Addons', format: 'text' },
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
      } catch (e) {
        setMsg({ text: `JSON inválido: ${e instanceof Error ? e.message : String(e)}`, ok: false })
        setSaving(false)
        return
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
          <button onClick={() => void load()} className="btn-ghost text-xs" disabled={saving}>Recarregar</button>
          <button
            onClick={() => void save()}
            disabled={saving || !dirty}
            className={`min-h-11 rounded-lg border px-3 py-1.5 text-xs font-bold transition ${
              dirty
                ? 'border-violet-400/30 bg-violet-400/15 text-violet-100 hover:bg-violet-400/25'
                : 'border-white/10 bg-white/[0.03] text-ink-500 cursor-not-allowed'
            }`}
          >
            {saving ? 'Salvando…' : 'Salvar'}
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
        </p>
      )}
    </div>
  )
}

function PlayerSettings() {
  const [volume, setVolume] = useState(() => Number(localStorage.getItem(PLAYER_KEYS.volume) ?? '1'))
  const [muted, setMuted] = useState(() => localStorage.getItem(PLAYER_KEYS.muted) === '1')
  const [name, setName] = useState(() => localStorage.getItem(PLAYER_KEYS.displayName) ?? '')
  const [audio, setAudio] = useState<AudioPreference>(audioPreference)

  useEffect(() => { localStorage.setItem(PLAYER_KEYS.volume, String(volume)) }, [volume])
  useEffect(() => { localStorage.setItem(PLAYER_KEYS.muted, muted ? '1' : '0') }, [muted])
  useEffect(() => { localStorage.setItem(PLAYER_KEYS.displayName, name) }, [name])
  useEffect(() => { setAudioPreference(audio) }, [audio])

  return (
    <div className="max-w-md space-y-5">
      <div>
        <label className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-ink-500">
          Volume padrão · {Math.round(volume * 100)}%
        </label>
        <input type="range" min={0} max={1} step={0.05} value={volume}
          onChange={e => setVolume(Number(e.target.value))} className="w-full accent-violet-500" />
      </div>
      <label className="flex items-center gap-2.5 text-sm text-ink-200">
        <input type="checkbox" checked={muted} onChange={e => setMuted(e.target.checked)} className="accent-violet-500" />
        Iniciar mudo
      </label>
      <div>
        <label className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-ink-500">Nome de exibição</label>
        <input value={name} onChange={e => setName(e.target.value)} placeholder="Você"
          className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-ink-200 outline-none focus:border-violet-400/40" />
      </div>
      <div>
        <label htmlFor="addon-audio" className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-ink-500">Áudio preferido nos addons</label>
        <select id="addon-audio" value={audio} onChange={e => setAudio(e.target.value as AudioPreference)}
          className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-ink-200 outline-none focus:border-violet-400/40 touch:min-h-11">
          <option value="">Indiferente</option>
          <option value="dub">Dublado</option>
          <option value="leg">Legendado</option>
        </select>
        <p className="mt-1 text-[11px] text-ink-500">Na mesma qualidade, os streams com esse áudio vêm primeiro (dual áudio serve aos dois).</p>
      </div>
      <p className="text-[11px] text-ink-500">Preferências do player ficam no navegador (localStorage), aplicadas na próxima reprodução.</p>
    </div>
  )
}

function DesktopSettings() {
  const bridge = window.electron
  const [preferences, setPreferences] = useState<{ minimizeToTray: boolean; trayAvailable: boolean } | null>(null)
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

  return (
    <div className="max-w-xl space-y-3">
      <DesktopUpdates />
      <div className="rounded-xl border border-white/10 bg-white/[0.025] p-4">
        <div className="flex items-start justify-between gap-5">
          <div>
            <h3 className="text-sm font-black text-ink-100">Minimizar para a bandeja</h3>
            <p className="mt-1 max-w-md text-xs leading-relaxed text-ink-500">
              Ao minimizar ou fechar a janela, o Hub continua em execução no ícone da bandeja. Clique nele para reabrir o app.
            </p>
          </div>
          <label className={`relative mt-0.5 inline-flex h-7 w-12 flex-shrink-0 items-center rounded-full transition ${
            preferences.minimizeToTray ? 'bg-violet-500' : 'bg-white/10'
          } ${preferences.trayAvailable ? 'cursor-pointer' : 'cursor-not-allowed opacity-50'}`}>
            <input
              type="checkbox"
              className="sr-only"
              checked={preferences.minimizeToTray}
              disabled={!preferences.trayAvailable || saving}
              onChange={event => void updateMinimizeToTray(event.target.checked)}
              aria-label="Minimizar para a bandeja do sistema"
            />
            <span className={`h-5 w-5 rounded-full bg-white shadow transition-transform ${preferences.minimizeToTray ? 'translate-x-6' : 'translate-x-1'}`} />
          </label>
        </div>
        {!preferences.trayAvailable && (
          <p className="mt-3 rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-xs text-amber-200">
            A bandeja do sistema não está disponível neste ambiente; a opção não pode ser ativada.
          </p>
        )}
      </div>
      {error && <p className="text-xs text-red-300">{error}</p>}
    </div>
  )
}

/** Lista de itens por padrão; o editor de texto fica como modo avançado. */
function ConfigItemsTab({ kind, backendReady }: { kind: ConfigItemKind; backendReady: boolean }) {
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
  // Link de addon recebido abre direto na aba Addons.
  const [tab, setTab] = useState<Tab>(() => (peekAddonLink() ? 'addons' : 'ajustes'))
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
        <div className="p-3 sm:p-4">
          {tab === 'ajustes'
            ? <div className="space-y-4">
              <SecretsPanel backendReady={backendReady} />
              <RuntimeSettingsForm backendReady={backendReady} />
            </div>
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
                : current.config === 'sources' || current.config === 'filters' || current.config === 'blocked_hosts'
                  ? <ConfigItemsTab key={current.config} kind={current.config} backendReady={backendReady} />
                  : current.config && <ConfigEditor config={current.config} format={current.format} backendReady={backendReady} />}
        </div>
      </div>
    </section>
  )
}
