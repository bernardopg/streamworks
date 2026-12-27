import { useCallback, useEffect, useState } from 'react'
import { createDevice, listDevices, revokeDevice } from '@/api/client'
import type { DeviceRecord } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'

// HUB-F5-ANDROID: o Android só alcança o gateway; cada aparelho recebe um
// token próprio (catálogo + favoritos/recentes), mostrado uma única vez e
// revogável sem afetar os demais nem o token de controle desta interface.

const SCOPE_LABEL: Record<string, string> = {
  catalog: 'catálogo',
  preferences: 'favoritos e recentes',
  addons: 'gerir addons',
}

function when(seconds: number | null): string {
  if (!seconds) return 'nunca'
  return new Date(seconds * 1000).toLocaleString('pt-BR')
}

export default function DeviceTokensPanel({ backendReady }: { backendReady: boolean }) {
  const [devices, setDevices] = useState<DeviceRecord[]>([])
  const [query, setQuery] = useState('')
  const [label, setLabel] = useState('')
  // Escopo "addons": fora do padrão; o dono marca para o aparelho poder
  // instalar e remover addons (ADD-05).
  const [manageAddons, setManageAddons] = useState(false)
  const [issued, setIssued] = useState<{ label: string; token: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)

  const load = useCallback(async () => {
    if (!backendReady) return
    try {
      const res = await listDevices()
      setDevices(res.devices ?? [])
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [backendReady])

  useEffect(() => deferEffect(load), [load])

  const issue = async () => {
    const name = label.trim()
    if (!name) return
    setBusy(true)
    setError(null)
    setCopied(false)
    try {
      const res = await createDevice(name, manageAddons ? ['catalog', 'preferences', 'addons'] : undefined)
      if (!res.ok || !res.token) throw new Error(res.error ?? 'Falha ao emitir o token')
      setIssued({ label: name, token: res.token })
      setLabel('')
      setManageAddons(false)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const revoke = async (device: DeviceRecord) => {
    setBusy(true)
    setError(null)
    try {
      await revokeDevice(device.id)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const copy = async () => {
    if (!issued) return
    try {
      await navigator.clipboard.writeText(issued.token)
      setCopied(true)
    } catch {
      setError('Não foi possível copiar; selecione o token e copie manualmente.')
    }
  }

  const active = devices.filter(device => !device.revoked_at && device.label.toLowerCase().includes(query.trim().toLowerCase()))
  const revoked = devices.filter(device => device.revoked_at)

  return (
    <div className="max-w-2xl space-y-4">
      <p className="text-xs leading-relaxed text-ink-500">
        No app Android, use como endpoint <code className="text-ink-300">https://&lt;gateway&gt;/catalog</code> e
        cole o token do aparelho. Ele lê o catálogo e sincroniza favoritos e recentes com o Hub;
        não autoriza nenhuma operação do pipeline.
      </p>

      <details open>
        <summary className="min-h-11 cursor-pointer text-sm">Acesso ao catálogo · servidor</summary>
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={event => { event.preventDefault(); void issue() }}
        >
          <label className="flex min-w-[min(14rem,100%)] flex-1 flex-col gap-1 text-[11px] font-bold uppercase tracking-wider text-ink-500">
            Nome do aparelho
            <input
              value={label}
              maxLength={64}
              onChange={event => setLabel(event.target.value)}
              placeholder="Ex.: TV da sala"
              className="rounded-lg border border-white/10 bg-black/30 px-3 py-2 text-sm font-normal normal-case tracking-normal text-ink-100"
            />
          </label>
          <label className="flex min-h-11 w-full cursor-pointer items-center gap-2 text-xs text-ink-300 sm:order-last">
            <input type="checkbox" checked={manageAddons} onChange={event => setManageAddons(event.target.checked)} className="h-4 w-4 accent-violet-500" />
            Este aparelho pode instalar e remover addons
          </label>
          {label.trim() && <p className="w-full text-xs text-violet-200">
            Novo aparelho · {label.trim()} → catálogo e preferências{manageAddons && ' + addons'}
          </p>}
          <button
            type="submit"
            disabled={busy || !label.trim() || !backendReady}
            className="min-h-11 rounded-lg bg-violet-500 px-4 text-sm font-bold text-white disabled:opacity-50"
          >
            Emitir token
          </button>
        </form>
      </details>

      {issued && (
        <div role="alert" className="space-y-2 rounded-xl border border-emerald-400/25 bg-emerald-500/[0.06] p-3">
          <p className="text-xs text-emerald-200">
            Token de <strong>{issued.label}</strong>. Ele não será mostrado de novo: copie agora.
          </p>
          <code className="block break-all rounded bg-black/40 p-2 text-xs text-ink-100">{issued.token}</code>
          <p className="text-xs leading-relaxed text-ink-400">
            Para ver este catálogo em outro app compatível com addons, instale nele{' '}
            <code className="break-all text-ink-300">https://&lt;gateway&gt;/catalog/addon/{issued.token}/manifest.json</code>.
            Emita um token só para esse app: a URL fica guardada nele.
          </p>
          <div className="flex gap-2">
            <button type="button" onClick={() => void copy()} className="rounded-lg border border-white/15 px-3 py-1.5 text-xs text-ink-100">
              {copied ? 'Copiado' : 'Copiar'}
            </button>
            <button type="button" onClick={() => setIssued(null)} className="rounded-lg px-3 py-1.5 text-xs text-ink-400">
              Fechar
            </button>
          </div>
        </div>
      )}

      {error && <p className="text-xs text-red-300">{error}</p>}

      <input type="search" aria-label="Buscar aparelho" placeholder="Buscar aparelho" value={query}
        onChange={event => setQuery(event.target.value)} className="min-h-11 w-full rounded-lg bg-black/30 px-3 text-sm" />
      <ul className="divide-y divide-white/5 rounded-xl border border-white/10" aria-label="Aparelhos ativos">
        {active.length === 0 && <li className="px-3 py-3 text-xs text-ink-500">{query.trim() ? 'Nenhum aparelho encontrado.' : 'Nenhum aparelho ativo.'}</li>}
        {active.map(device => (
          <li key={device.id} className="flex flex-wrap items-center justify-between gap-3 px-3 py-2.5">
            <div>
              <div className="text-sm font-bold text-ink-100">{device.label}</div>
              <div className="text-[11px] text-ink-500">
                {device.scopes.map(scope => SCOPE_LABEL[scope] ?? scope).join(' + ')} · último uso {when(device.last_used_at)}
              </div>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => void revoke(device)}
              className="rounded-lg border border-rose-400/30 px-3 py-1.5 text-xs text-rose-200 disabled:opacity-50"
            >
              Revogar
            </button>
          </li>
        ))}
      </ul>

      {revoked.length > 0 && (
        <p className="text-[11px] text-ink-500">
          Revogados: {revoked.map(device => device.label).join(', ')}
        </p>
      )}
    </div>
  )
}
