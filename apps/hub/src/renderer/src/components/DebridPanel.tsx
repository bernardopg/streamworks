import { useCallback, useEffect, useState } from 'react'
import { changeSecret, fetchDebridServices, testDebridKey } from '@/api/client'
import type { DebridService } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'

// ADD-07: contas debrid do usuário. A chave só sobe: o servidor responde
// definido ou ausente, e nenhuma mensagem de erro daqui repete o que foi
// digitado.

type Result = { ok: boolean; text: string }

function DebridCard({ service, onChanged }: { service: DebridService; onChanged: () => Promise<void> }) {
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Result | null>(null)
  const { name, defined, secret } = service

  const run = async (action: () => Promise<Result>) => {
    setBusy(true)
    setResult(null)
    try {
      setResult(await action())
    } finally {
      setBusy(false)
    }
  }

  const save = (value: string) => run(async () => {
    setEditing(false)
    try {
      const saved = await changeSecret({ action: 'set', key: secret, value })
      if (!saved.ok) throw new Error()
    } catch {
      return { ok: false, text: 'Não foi possível guardar a chave.' }
    }
    await onChanged()
    return { ok: true, text: 'Chave guardada. Teste para conferir a conta.' }
  })

  const revoke = () => run(async () => {
    let still: boolean
    try {
      const revoked = await changeSecret({ action: 'revoke', key: secret })
      if (!revoked.ok) throw new Error()
      still = revoked.secret.defined
    } catch {
      return { ok: false, text: 'Não foi possível revogar a chave.' }
    }
    await onChanged()
    return { ok: true, text: still ? 'Chave do Hub revogada; vale a do .env do servidor.' : 'Chave revogada neste servidor.' }
  })

  const test = () => run(async () => {
    try {
      const { expires_at } = await testDebridKey(service.id)
      const until = expires_at ? ` Assinatura até ${new Date(expires_at * 1000).toLocaleDateString('pt-BR')}.` : ''
      return { ok: true, text: `Conta ativa.${until}` }
    } catch (error) {
      return { ok: false, text: error instanceof Error ? error.message : String(error) }
    }
  })

  return (
    <li className="space-y-2 rounded-2xl border border-white/10 bg-white/[0.03] p-3 text-xs text-ink-400">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <strong className="text-sm text-ink-100">{name}</strong>
          <span className={`ml-2 rounded-full border px-2 py-0.5 text-[10px] font-bold ${defined ? 'border-emerald-400/30 bg-emerald-500/10 text-emerald-200' : 'border-white/10 text-ink-500'}`}>{defined ? 'Definida' : 'Ausente'}</span>
        </div>
        {!editing && (
          <div className="flex flex-wrap gap-1">
            <button type="button" className="btn-ghost min-h-11" aria-label={`${defined ? 'Trocar' : 'Definir'} chave ${name}`} disabled={busy} onClick={() => { setResult(null); setEditing(true) }}>{defined ? 'Trocar' : 'Definir'}</button>
            {defined && <button type="button" className="btn-ghost min-h-11" aria-label={`Testar chave ${name}`} disabled={busy} onClick={() => void test()}>Testar</button>}
            {defined && <button type="button" className="btn-ghost min-h-11 text-red-300" aria-label={`Revogar chave ${name}`} disabled={busy} onClick={() => { if (window.confirm(`Revogar a chave ${name}?`)) void revoke() }}>Revogar</button>}
          </div>
        )}
      </div>
      {!service.cache_check && <p>Não informa o que está em cache: o player só descobre ao pedir o título.</p>}
      {service.usenet && <p>Também resolve NZB (Usenet).</p>}
      {editing && (
        <form className="flex flex-wrap items-center gap-2" onSubmit={event => {
          event.preventDefault()
          const input = event.currentTarget.elements.namedItem('value') as HTMLInputElement
          const { value } = input
          input.value = ''
          void save(value)
        }}>
          <input type="password" autoComplete="new-password" name="value" required aria-label={`Chave de API ${name}`}
            className="min-h-11 min-w-0 basis-full rounded-lg border border-white/10 bg-black/40 px-3 text-sm text-ink-100 sm:flex-1" />
          <button className="btn-ghost min-h-11 text-violet-200">Guardar chave</button>
          <button type="button" className="btn-ghost min-h-11" onClick={() => setEditing(false)}>Cancelar</button>
        </form>
      )}
      {busy && <p role="status">Aguarde…</p>}
      {result && <p role={result.ok ? 'status' : 'alert'} className={result.ok ? 'text-emerald-200' : 'text-red-300'}>{result.text}</p>}
    </li>
  )
}

export default function DebridPanel({ backendReady }: { backendReady: boolean }) {
  const [services, setServices] = useState<DebridService[]>([])
  const load = useCallback(async () => {
    if (!backendReady) return
    try {
      setServices((await fetchDebridServices()).services ?? [])
    } catch {
      // Servidor anterior ao ADD-07: o cartão não aparece, o resto da tela segue.
    }
  }, [backendReady])
  useEffect(() => deferEffect(load), [load])

  if (!services.length) return null
  const count = services.filter(service => service.defined).length
  return (
    <details className="rounded-xl border border-white/10 bg-white/[0.025] px-4">
      <summary className="cursor-pointer py-3 text-xs font-bold uppercase tracking-wider text-ink-300">
        Contas debrid{count > 0 && ` · ${count} ${count === 1 ? 'definida' : 'definidas'}`}
      </summary>
      <p className="pb-3 text-xs leading-relaxed text-ink-500">
        Com uma conta sua, um torrent que o serviço já tem pronto toca como link comum, sem P2P neste servidor.
        O serviço vê o título pedido e o endereço IP do servidor. A chave fica guardada só no servidor.
      </p>
      <ul className="space-y-2 pb-4" aria-label="Contas debrid">
        {services.map(service => <DebridCard key={service.id} service={service} onChanged={load} />)}
      </ul>
    </details>
  )
}
