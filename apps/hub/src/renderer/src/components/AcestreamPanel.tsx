import { useCallback, useEffect, useState } from 'react'
import { changeSecret, fetchAcestreamEngine, testAcestreamEngine } from '@/api/client'
import type { AcestreamEngine } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'

// ADD-21: motor AceStream do usuário. O endereço só sobe: o servidor responde
// definido ou ausente, e nenhuma mensagem daqui repete o que foi digitado.

type Result = { ok: boolean; text: string }

export default function AcestreamPanel({ backendReady }: { backendReady: boolean }) {
  const [engine, setEngine] = useState<AcestreamEngine | null>(null)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Result | null>(null)
  const load = useCallback(async () => {
    if (!backendReady) return
    try {
      const found = await fetchAcestreamEngine()
      setEngine(found.secret ? found : null)
    } catch {
      // Servidor anterior ao ADD-21: o cartão não aparece, o resto da tela segue.
    }
  }, [backendReady])
  useEffect(() => deferEffect(load), [load])

  if (!engine) return null
  const { defined, secret } = engine

  const run = async (action: () => Promise<Result>) => {
    setBusy(true)
    setResult(null)
    try {
      setResult(await action())
    } finally {
      setBusy(false)
    }
  }
  const change = (body: Parameters<typeof changeSecret>[0], done: string, failed: string) => run(async () => {
    setEditing(false)
    let still: boolean
    try {
      const saved = await changeSecret(body)
      if (!saved.ok) throw new Error()
      still = saved.secret.defined
    } catch {
      return { ok: false, text: failed }
    }
    await load()
    return { ok: true, text: body.action === 'revoke' && still ? 'Motor do Hub removido; vale o do .env do servidor.' : done }
  })
  const test = () => run(async () => {
    try {
      const { version } = await testAcestreamEngine()
      return { ok: true, text: `Motor respondeu${version && ` (versão ${version})`}.` }
    } catch (error) {
      return { ok: false, text: error instanceof Error ? error.message : String(error) }
    }
  })

  return (
    <details className="rounded-xl border border-white/10 bg-white/[0.025] px-4">
      <summary className="cursor-pointer py-3 text-xs font-bold uppercase tracking-wider text-ink-300">
        Motor AceStream{defined && ' · definido'}
      </summary>
      <div className="space-y-3 pb-4 text-xs leading-relaxed text-ink-500">
        <p>
          Com um motor AceStream seu, as fontes <span className="font-mono">acestream://</span> tocam por este servidor,
          só quando você as escolhe. O host do motor precisa estar liberado no servidor, em{' '}
          <span className="font-mono">STREAMWORKS_ADDON_ALLOWED_HOSTS</span>.
        </p>
        <p role="note" className="text-amber-200/80">{engine.notice}.</p>
        {editing ? (
          <form className="flex flex-wrap items-center gap-2" onSubmit={event => {
            event.preventDefault()
            const { value } = event.currentTarget.elements.namedItem('value') as HTMLInputElement
            void change({ action: 'set', key: secret, value }, 'Endereço guardado. Teste para conferir o motor.', 'Não foi possível guardar o endereço.')
          }}>
            <input type="url" autoComplete="off" name="value" required placeholder="http://maquina:6878" aria-label="Endereço do motor AceStream"
              className="min-h-11 min-w-0 basis-full rounded-lg border border-white/10 bg-black/40 px-3 text-sm text-ink-100 sm:flex-1" />
            <button className="btn-ghost min-h-11 text-violet-200">Guardar endereço</button>
            <button type="button" className="btn-ghost min-h-11" onClick={() => setEditing(false)}>Cancelar</button>
          </form>
        ) : (
          <div className="flex flex-wrap gap-1">
            <button type="button" className="btn-ghost min-h-11" disabled={busy} onClick={() => { setResult(null); setEditing(true) }}>{defined ? 'Trocar motor' : 'Definir motor'}</button>
            {defined && <button type="button" className="btn-ghost min-h-11" disabled={busy} onClick={() => void test()}>Testar motor</button>}
            {defined && <button type="button" className="btn-ghost min-h-11 text-red-300" disabled={busy} onClick={() => {
              if (window.confirm('Remover o motor AceStream?')) void change({ action: 'revoke', key: secret }, 'Motor removido deste servidor.', 'Não foi possível remover o motor.')
            }}>Remover motor</button>}
          </div>
        )}
        {busy && <p role="status">Aguarde…</p>}
        {result && <p role={result.ok ? 'status' : 'alert'} className={result.ok ? 'text-emerald-200' : 'text-red-300'}>{result.text}</p>}
      </div>
    </details>
  )
}
