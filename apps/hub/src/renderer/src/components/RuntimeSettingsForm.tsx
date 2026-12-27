import { ChevronDown } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { getRuntimeSettings, saveRuntimeSettings } from '@/api/client'
import type { RuntimeSetting, RuntimeSettingsResponse } from '@/api/client'
import { applyLabel } from '@/lib/configItems'
import { deferEffect } from '@/lib/deferEffect'

const inputClass = 'min-w-0 w-full min-h-11 rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-ink-200 outline-none focus:border-violet-400/40'

function isTrue(value: string | undefined): boolean {
  return value != null && ['1', 'true', 'yes', 'on'].includes(value.toLowerCase())
}

/** Mesma regra de limites do backend, para o erro aparecer antes de salvar. */
export function fieldError(setting: RuntimeSetting, value: string): string | null {
  if (value === '' || setting.kind === 'bool' || setting.kind === 'choice') return null
  const n = Number(value)
  if (!Number.isFinite(n)) return 'número inválido'
  if (setting.kind === 'int' && !Number.isInteger(n)) return 'esperado inteiro'
  if (setting.minimum != null && n < setting.minimum) return `mínimo ${setting.minimum}`
  if (setting.maximum != null && n > setting.maximum) return `máximo ${setting.maximum}`
  return null
}

function Field({ setting, value, base, origin, onChange }: {
  setting: RuntimeSetting
  value: string
  base: string | undefined
  origin: string
  onChange: (value: string) => void
}) {
  const id = `rs-${setting.key}`
  const inherited = base ?? String(setting.default ?? '')
  const placeholder = base != null ? `${origin}: ${base}` : setting.placeholder || inherited || 'padrão do código'
  const overridden = value !== ''
  const error = fieldError(setting, value)
  let control
  if (setting.kind === 'bool') {
    const checked = overridden ? isTrue(value) : isTrue(inherited)
    control = (
      <label className={`relative inline-flex h-11 w-12 flex-shrink-0 cursor-pointer items-center rounded-full transition ${checked ? 'bg-violet-500' : 'bg-white/10'}`}>
        <input id={id} type="checkbox" role="switch" checked={checked} className="sr-only"
          onChange={e => onChange(e.target.checked ? '1' : '0')} />
        <span className={`h-5 w-5 rounded-full bg-white shadow transition-transform ${checked ? 'translate-x-6' : 'translate-x-1'}`} />
      </label>
    )
  } else if (setting.kind === 'choice') {
    control = (
      <select id={id} value={value} onChange={e => onChange(e.target.value)} className={inputClass}>
        <option value="">{placeholder}</option>
        {setting.choices.map(choice => <option key={choice} value={choice}>{choice}</option>)}
      </select>
    )
  } else {
    control = (
      <input id={id} type="number" inputMode="decimal" value={value}
        step={setting.kind === 'int' ? 1 : 'any'}
        min={setting.minimum ?? undefined} max={setting.maximum ?? undefined}
        placeholder={placeholder}
        onChange={e => onChange(e.target.value)} className={inputClass} aria-invalid={error != null} />
    )
  }
  return (
    <div className="grid gap-2 py-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,220px)] sm:items-center">
      <div>
        <label htmlFor={id} className="flex flex-wrap items-center gap-2 text-sm font-semibold text-ink-100">
          {setting.label}
          {overridden && <span className="rounded bg-violet-400/15 px-1.5 py-0.5 text-[10px] font-bold uppercase text-violet-200">ajustado na UI</span>}
        </label>
        <p className="mt-0.5 font-mono text-[10px] text-ink-500">{setting.key}</p>
        {setting.help && <p className="mt-1 text-xs text-ink-500">{setting.help}</p>}
        <p className="mt-1 text-[11px] text-ink-600">
          {overridden ? 'Definido na UI. ' : ''}Herdado de {origin}: {inherited || 'automático'}.
          {setting.minimum != null && setting.maximum != null && ` Entre ${setting.minimum} e ${setting.maximum}.`}
        </p>
        {(setting.apply || !!setting.consumers?.length) && <p className="mt-1 text-xs text-violet-200">
          {[setting.consumers?.join(', '), setting.apply && applyLabel[setting.apply]].filter(Boolean).join(' · ')}
        </p>}
        {error && <p className="mt-1 text-xs text-red-300">{error}</p>}
      </div>
      <div className="flex min-w-0 items-center gap-2">
        {control}
        {overridden && (
          <button type="button" onClick={() => onChange('')} className="btn-ghost min-h-11 text-xs" title="Voltar ao valor herdado">
            Restaurar
          </button>
        )}
      </div>
    </div>
  )
}

export default function RuntimeSettingsForm({ backendReady }: { backendReady: boolean }) {
  const [data, setData] = useState<RuntimeSettingsResponse | null>(null)
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null)
  const [query, setQuery] = useState('')

  const load = useCallback(async () => {
    if (!backendReady) return
    setMsg(null)
    try {
      const res = await getRuntimeSettings()
      setData(res)
      setDraft(res.values)
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : String(e), ok: false })
    }
  }, [backendReady])

  useEffect(() => deferEffect(load), [load])

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const out = new Map<string, RuntimeSetting[]>()
    for (const s of data?.settings ?? []) {
      if (needle && !`${s.label} ${s.key} ${s.help} ${s.group}`.toLowerCase().includes(needle)) continue
      out.set(s.group, [...(out.get(s.group) ?? []), s])
    }
    return [...out]
  }, [data, query])

  const changes = data?.settings.filter(s => (draft[s.key] ?? '') !== (data.values[s.key] ?? '')) ?? []
  const dirty = changes.length > 0
  const invalid = data?.settings.some(s => fieldError(s, draft[s.key] ?? '') != null) ?? false

  const save = async () => {
    setSaving(true)
    setMsg(null)
    try {
      const env = Object.fromEntries(Object.entries(draft).filter(([, v]) => v !== ''))
      const res = await saveRuntimeSettings(env)
      if (!res.ok) throw new Error(res.error ?? 'Falha ao salvar')
      // O POST antigo só devolve env. Releia o carimbo sem perder o sucesso da gravação.
      const fresh = data?.version == null ? null : await getRuntimeSettings().catch(() => null)
      setData(prev => prev && (fresh ?? { ...prev, version: undefined, values: res.env ?? env }))
      setDraft(fresh?.values ?? res.env ?? env)
      setMsg({ text: data?.settings.some(s => s.apply) ? 'Salvo. Confira quando cada ajuste passa a valer.' : 'Salvo. Vale a partir do próximo run, sem recriar contêineres.', ok: true })
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : String(e), ok: false })
    } finally {
      setSaving(false)
    }
  }

  if (!data) {
    return msg
      ? <p className="text-sm text-red-300">{msg.text}</p>
      : <div className="skeleton h-64 w-full rounded-xl" aria-label="Carregando ajustes" />
  }

  const origin = (s: RuntimeSetting) => data.base[s.key] == null ? 'código' : data.origins?.[s.key] ?? '.env ou compose'
  const describe = (s: RuntimeSetting, value: string | undefined) => value
    ? `${value} (UI)`
    : `${data.base[s.key] ?? (s.default || 'automático')} (${origin(s)})`

  return (
    <div className="space-y-4 [overflow-wrap:anywhere]">
      {data.version != null && data.version !== '' && <p className="text-xs text-violet-200">
        Versão {data.version}{data.updated_at && ` · ${new Date(data.updated_at).toLocaleString('pt-BR')}`} ·{' '}
        {data.run_version == null || data.run_version === '' ? 'Último run sem versão registrada'
          : data.version === data.run_version ? 'Último run usou esta versão' : `Último run usou outra versão (${data.run_version})`}
      </p>}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <p className="max-w-2xl text-xs text-ink-500">
          Gravado em <span className="font-mono">config/runtime_settings.json</span>. Campos vazios usam o ambiente do servidor (.env ou compose) ou o padrão do código.
        </p>
        <div className="flex flex-shrink-0 gap-2 whitespace-nowrap">
          <button onClick={() => void load()} className="btn-ghost min-h-11 text-xs" disabled={saving}>Recarregar</button>
          <button onClick={() => void save()} disabled={saving || !dirty || invalid}
            className={`min-h-11 rounded-lg border px-3 py-1.5 text-xs font-bold transition ${
              dirty && !invalid
                ? 'border-violet-400/30 bg-violet-400/15 text-violet-100 hover:bg-violet-400/25'
                : 'cursor-not-allowed border-white/10 bg-white/[0.03] text-ink-500'
            }`}>
            {saving ? 'Salvando…' : 'Salvar'}
          </button>
        </div>
      </div>
      {dirty && <ul aria-label="Alterações pendentes" className="rounded-xl bg-violet-400/10 p-3 text-sm text-violet-100">
        {changes.map(s => <li key={s.key}>{s.label} · {describe(s, data.values[s.key])} → {describe(s, draft[s.key])}</li>)}
      </ul>}
      {msg && (
        <div className={`rounded-lg border px-3 py-2 text-sm ${
          msg.ok ? 'border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-200' : 'border-red-400/20 bg-red-400/[0.06] text-red-300'
        }`}>{msg.text}</div>
      )}
      <input type="search" value={query} onChange={e => setQuery(e.target.value)}
        placeholder="Buscar ajuste por nome ou chave" aria-label="Buscar ajuste" className={`${inputClass} min-h-11`} />
      {groups.length === 0 && (
        <p className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center text-sm text-ink-500">Nenhum ajuste para esta busca.</p>
      )}
      {groups.map(([group, settings]) => {
        const adjusted = settings.filter(s => (draft[s.key] ?? '') !== '').length
        return (
          <details key={group} open className="group rounded-xl border border-white/10 bg-white/[0.025] px-4">
            <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 py-2 [&::-webkit-details-marker]:hidden">
              <h3 className="text-[11px] font-bold uppercase tracking-wider text-ink-400">{group}</h3>
              <span className="text-[11px] text-ink-500">
                {adjusted > 0 ? `${adjusted} de ${settings.length} ajustados` : `${settings.length} ${settings.length === 1 ? 'ajuste' : 'ajustes'}`}
                <ChevronDown size={12} className="ml-2 inline-block transition-transform group-open:rotate-180" aria-hidden="true" />
              </span>
            </summary>
            <div className="divide-y divide-white/5 border-t border-white/5">
              {settings.map(s => (
                <Field key={s.key} setting={s} value={draft[s.key] ?? ''} base={data.base[s.key]} origin={origin(s)}
                  onChange={v => setDraft(prev => ({ ...prev, [s.key]: v }))} />
              ))}
            </div>
          </details>
        )
      })}
    </div>
  )
}
