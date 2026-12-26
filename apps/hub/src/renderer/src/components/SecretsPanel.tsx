import { useEffect, useState } from 'react'
import { changeSecret, getSecrets, type SecretInfo } from '@/api/client'
import { applyLabel } from '@/lib/configItems'

function SecretRow({ initial }: { initial: SecretInfo }) {
  const [secret, setSecret] = useState(initial)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const { key, label, defined, revocable, source, help, apply, updated_at } = secret

  async function save(value?: string) {
    if (value === undefined && !window.confirm(`Revogar ${label}? Se houver um valor no .env, ele voltará a valer.`)) return
    setBusy(true)
    setError(false)
    setEditing(false)
    try {
      const result = await changeSecret(value === undefined ? { action: 'revoke', key } : { action: 'set', key, value })
      if (result.ok) setSecret(result.secret)
      else setError(true)
    } catch {
      // Nunca reproduzir uma mensagem do servidor que possa conter o valor enviado.
      setError(true)
    } finally {
      setBusy(false)
    }
  }

  return <div className="space-y-1 border-t border-white/5 py-3 text-xs text-ink-400">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div>
        <strong className="text-sm text-ink-100">{label}</strong>
        <span role="status" className="ml-2 text-violet-200">{defined ? 'Definido' : 'Ausente'}{source && ` · ${source === 'env' ? '.env' : 'Hub'}`}</span>
      </div>
      {!editing && <div>
        <button className="btn-ghost min-h-11" disabled={busy} onClick={() => { setError(false); setEditing(true) }}>{defined ? 'Trocar' : 'Definir'}</button>
        {revocable && <button className="btn-ghost min-h-11 text-red-300" disabled={busy} onClick={() => void save()}>Revogar</button>}
      </div>}
    </div>
    <p>{help}</p>
    <p>{key} · {applyLabel[apply]}{updated_at && ` · ${new Date(updated_at).toLocaleString('pt-BR')}`}</p>
    {editing && <form className="flex flex-wrap items-center gap-2 pt-2" onSubmit={e => {
      e.preventDefault()
      const input = e.currentTarget.elements.namedItem('value') as HTMLInputElement
      void save(input.value)
      input.value = ''
    }}>
      <input type="password" autoComplete="new-password" name="value" required aria-label={`Novo valor de ${label}`}
        className="min-h-11 min-w-0 basis-full sm:flex-1 rounded-lg border border-white/10 bg-black/40 px-3 text-sm text-ink-100" />
      <button className="btn-ghost min-h-11 text-violet-200">Salvar segredo</button>
      <button type="button" className="btn-ghost min-h-11" onClick={() => setEditing(false)}>Cancelar</button>
    </form>}
    {error && <p role="alert" className="text-red-300">Não foi possível alterar o segredo.</p>}
  </div>
}

export default function SecretsPanel({ backendReady }: { backendReady: boolean }) {
  const [items, setItems] = useState<SecretInfo[]>([])
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    if (!backendReady) return
    let active = true
    getSecrets().then(rows => { if (active) setItems(rows) }).catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [backendReady])
  if (failed) return <p role="alert" className="text-sm text-red-300">Não foi possível consultar os segredos.</p>
  if (!items.length) return null
  return <details className="rounded-xl border border-white/10 bg-white/[0.025] px-4 [overflow-wrap:anywhere]">
    <summary className="cursor-pointer py-3 text-xs font-bold uppercase tracking-wider text-ink-300">Segredos</summary>
    {items.map(secret => <SecretRow key={secret.key} initial={secret} />)}
  </details>
}
