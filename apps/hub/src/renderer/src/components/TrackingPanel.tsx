import { useCallback, useEffect, useRef, useState } from 'react'
import { cancelTracking, connectTracking, disconnectTracking, fetchTracking, pollTracking, updateTracking } from '@/api/client'
import type { TrackingService } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'
import { forgetServices } from '@/lib/tracking'

// ADD-11: contas do Trakt e do SIMKL. O login é por código: a pessoa o digita no
// site do serviço, e a senha dela nunca passa por aqui.

interface Login { user_code: string; verification_url: string; interval: number }

const ENDED: Record<string, string> = {
  denied: 'O pedido foi recusado no site do serviço.',
  expired: 'O código venceu. Peça outro.',
  cancelled: 'Login cancelado.',
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function ServiceCard({ service, onChange }: { service: TrackingService; onChange: (services?: TrackingService[]) => void }) {
  const [login, setLogin] = useState<Login | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // Quem dita o ritmo é o servidor: `interval` volta em cada resposta.
  useEffect(() => {
    if (!login) return undefined
    let current = true
    const timer = window.setTimeout(() => {
      pollTracking(service.id)
        .then(answer => {
          if (!current) return
          if (answer.status === 'pending') setLogin({ ...login, interval: answer.interval ?? login.interval })
          else {
            setLogin(null)
            setNote(ENDED[answer.status] ?? '')
            onChange()
          }
        })
        // Uma resposta perdida não encerra o login: o código segue valendo.
        .catch(error => { if (current) { setNote(message(error)); setLogin({ ...login }) } })
    }, login.interval * 1000)
    return () => { current = false; window.clearTimeout(timer) }
  }, [login, onChange, service.id])

  const run = async (action: () => Promise<void>) => {
    setBusy(true)
    setNote('')
    try {
      await action()
    } catch (error) {
      if (alive.current) setNote(message(error))
    } finally {
      if (alive.current) setBusy(false)
    }
  }
  const connect = () => run(async () => {
    const code = await connectTracking(service.id)
    if (alive.current) setLogin(code)
  })
  const cancel = () => run(async () => {
    setLogin(null)
    onChange((await cancelTracking(service.id)).services)
  })
  const disconnect = () => run(async () => {
    setLogin(null)
    onChange((await disconnectTracking(service.id)).services)
  })
  const toggle = (enabled: boolean) => run(async () => { onChange((await updateTracking(service.id, enabled)).services) })

  const status = !service.configured
    ? 'Sem Client ID'
    : service.needs_login ? 'Precisa entrar de novo' : !service.connected ? 'Desconectado' : service.enabled ? 'Conectado' : 'Pausado'
  return (
    <section aria-label={service.name} className="space-y-3 rounded-xl border border-white/10 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-bold text-ink-100">{service.name} <span role="status" className="ml-2 text-xs font-normal text-violet-200">{status}</span></h4>
        <div className="flex flex-wrap gap-2">
          {service.configured && !login && (!service.connected || service.needs_login) && (
            <button className="btn-ghost min-h-11 text-xs text-violet-200" disabled={busy} onClick={() => void connect()}>Conectar {service.name}</button>
          )}
          {service.connected && <button className="btn-ghost min-h-11 text-xs text-red-300" disabled={busy} onClick={() => void disconnect()}>Desconectar {service.name}</button>}
        </div>
      </div>
      {!service.configured && (
        <p className="text-xs text-ink-400">Crie um aplicativo na sua conta do {service.name} e guarde <span className="font-mono">{service.keys[0]}</span> em Ajustes → Segredos.</p>
      )}
      {login && (
        <div className="space-y-2 rounded-lg bg-violet-400/10 p-3 text-sm text-ink-100">
          <p>Abra <a className="text-violet-200 underline" href={login.verification_url} target="_blank" rel="noreferrer noopener">{login.verification_url}</a> e digite:</p>
          <p className="select-all font-mono text-2xl font-black tracking-[0.2em]">{login.user_code}</p>
          <button className="btn-ghost min-h-11 text-xs" onClick={() => void cancel()}>Cancelar</button>
        </div>
      )}
      {service.connected && (
        <label className="flex min-h-11 items-center gap-2.5 text-sm text-ink-200">
          <input type="checkbox" checked={service.enabled} disabled={busy} onChange={event => void toggle(event.target.checked)} className="accent-violet-500" />
          Marcar no {service.name} o que eu assistir
        </label>
      )}
      {service.pending > 0 && <p className="text-xs text-ink-400">{service.pending === 1 ? '1 evento espera' : `${service.pending} eventos esperam`} o serviço responder.</p>}
      {(note || service.error) && <p role="alert" className="text-xs text-amber-200">{note || service.error}</p>}
    </section>
  )
}

export default function TrackingPanel({ backendReady }: { backendReady: boolean }) {
  const [services, setServices] = useState<TrackingService[] | null>(null)
  const [failed, setFailed] = useState('')
  const refresh = useCallback((next?: TrackingService[]) => {
    forgetServices()
    if (next) { setServices(next); return }
    fetchTracking().then(response => { setServices(response.services); setFailed('') }).catch(error => setFailed(message(error)))
  }, [])
  useEffect(() => (backendReady ? deferEffect(() => refresh()) : undefined), [backendReady, refresh])
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-bold text-ink-100">Trakt e SIMKL</h3>
      <p className="text-xs text-ink-400">Desligado por padrão. Conectado, o servidor conta ao serviço quando você começa, pausa e termina um filme ou episódio com id do IMDb ou do TMDB.</p>
      {failed && <p role="alert" className="text-sm text-red-300">Não foi possível consultar as contas: {failed}</p>}
      {services?.map(service => <ServiceCard key={service.id} service={service} onChange={refresh} />)}
    </div>
  )
}
