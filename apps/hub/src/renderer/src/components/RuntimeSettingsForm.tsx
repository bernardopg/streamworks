import { useCallback, useEffect, useMemo, useState } from 'react'
import { getRuntimeSettings, saveRuntimeSettings } from '@/api/client'
import type { RuntimeSetting, RuntimeSettingsResponse } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'

const inputClass = 'w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-ink-200 outline-none focus:border-violet-400/40'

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

function Field({ setting, value, base, onChange }: {
  setting: RuntimeSetting
  value: string
  base: string | undefined
  onChange: (value: string) => void
}) {
  const id = `rs-${setting.key}`
  const overridden = value !== ''
  const error = fieldError(setting, value)
  let control
  if (setting.kind === 'bool') {
    const checked = overridden ? isTrue(value) : isTrue(base)
    control = (
      <input id={id} type="checkbox" checked={checked} className="h-5 w-5 accent-violet-500"
        onChange={e => onChange(e.target.checked ? '1' : '0')} />
    )
  } else if (setting.kind === 'choice') {
    control = (
      <select id={id} value={value} onChange={e => onChange(e.target.value)} className={inputClass}>
        <option value="">{base ? `.env: ${base}` : 'padrão do código'}</option>
        {setting.choices.map(choice => <option key={choice} value={choice}>{choice}</option>)}
      </select>
    )
  } else {
    control = (
      <input id={id} type="number" inputMode="decimal" value={value}
        step={setting.kind === 'int' ? 1 : 'any'}
        min={setting.minimum ?? undefined} max={setting.maximum ?? undefined}
        placeholder={base ? `.env: ${base}` : 'padrão do código'}
        onChange={e => onChange(e.target.value)} className={inputClass} aria-invalid={error != null} />
    )
  }
  return (
    <div className="grid gap-2 py-3 sm:grid-cols-[1fr_minmax(0,220px)] sm:items-center">
      <div>
        <label htmlFor={id} className="flex flex-wrap items-center gap-2 text-sm font-semibold text-ink-100">
          {setting.label}
          {overridden && <span className="rounded bg-violet-400/15 px-1.5 py-0.5 text-[10px] font-bold uppercase text-violet-200">ajustado</span>}
        </label>
        <p className="mt-0.5 font-mono text-[10px] text-ink-500">{setting.key}</p>
        {setting.help && <p className="mt-1 text-xs text-ink-500">{setting.help}</p>}
        {error && <p className="mt-1 text-xs text-red-300">{error}</p>}
      </div>
      <div className="flex items-center gap-2">
        {control}
        {overridden && (
          <button type="button" onClick={() => onChange('')} className="btn-ghost min-h-11 text-xs" title="Voltar ao valor do .env">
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
    const out = new Map<string, RuntimeSetting[]>()
    for (const s of data?.settings ?? []) out.set(s.group, [...(out.get(s.group) ?? []), s])
    return [...out]
  }, [data])

  const dirty = data != null && JSON.stringify(Object.entries(draft).filter(([, v]) => v !== '').sort())
    !== JSON.stringify(Object.entries(data.values).sort())
  const invalid = data?.settings.some(s => fieldError(s, draft[s.key] ?? '') != null) ?? false

  const save = async () => {
    setSaving(true)
    setMsg(null)
    try {
      const env = Object.fromEntries(Object.entries(draft).filter(([, v]) => v !== ''))
      const res = await saveRuntimeSettings(env)
      if (!res.ok) throw new Error(res.error ?? 'Falha ao salvar')
      setData(prev => prev && { ...prev, values: res.env ?? env })
      setDraft(res.env ?? env)
      setMsg({ text: 'Salvo. Vale a partir do próximo run, sem recriar contêineres.', ok: true })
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

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <p className="max-w-2xl text-xs text-ink-500">
          Gravado em <span className="font-mono">config/runtime_settings.json</span>. Campos vazios herdam o <span className="font-mono">.env</span>; segredos e caminhos continuam só lá.
        </p>
        <div className="flex gap-2">
          <button onClick={() => void load()} className="btn-ghost text-xs" disabled={saving}>Recarregar</button>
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
      {msg && (
        <div className={`rounded-lg border px-3 py-2 text-sm ${
          msg.ok ? 'border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-200' : 'border-red-400/20 bg-red-400/[0.06] text-red-300'
        }`}>{msg.text}</div>
      )}
      {groups.map(([group, settings]) => (
        <section key={group} className="rounded-xl border border-white/10 bg-white/[0.025] px-4">
          <h3 className="pt-3 text-[11px] font-bold uppercase tracking-wider text-ink-500">{group}</h3>
          <div className="divide-y divide-white/5">
            {settings.map(s => (
              <Field key={s.key} setting={s} value={draft[s.key] ?? ''} base={data.base[s.key]}
                onChange={v => setDraft(prev => ({ ...prev, [s.key]: v }))} />
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}
