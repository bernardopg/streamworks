import { useEffect, useRef, useState } from 'react'
import { ExternalLink, Tv } from 'lucide-react'
import { fetchAddonPairStatus, sendAddonToTv } from '@/api/client'
import type { AddonPairStatus } from '@/api/client'
import { ADDON_LINK_EVENT, normalizeTvCode, takeTvCode } from '@/lib/addonLink'

// ADD-05: a TV mostra um código; aqui se digita o código e a URL do addon. O
// servidor confere o manifesto e a TV instala. O recibo do envio conta como
// terminou, sem dar acesso à URL nem à TV.

const FIELD = 'min-h-11 rounded-lg border border-white/10 bg-black/30 px-3 text-sm font-normal normal-case tracking-normal text-ink-100 outline-none focus:border-violet-400/50 focus:ring-2 focus:ring-violet-400/20'
const LABEL = 'flex flex-col gap-1 text-[11px] font-bold uppercase tracking-wider text-ink-500'
const CODE_LENGTH = 6

interface Sent {
  receipt: string
  name: string
  /** Intervalo entre consultas e prazo da TV, em milissegundos. */
  every: number
  until: number
  status: AddonPairStatus
  error: string
}

function outcome({ status, name, error }: Sent): { text: string; tone: 'wait' | 'ok' | 'bad' } {
  if (status === 'installed') return { text: `${name} foi instalado na TV.`, tone: 'ok' }
  if (status === 'failed') return { text: `A TV recebeu ${name}, mas não instalou${error ? `: ${error}` : '.'}`, tone: 'bad' }
  if (status === 'expired' || status === 'cancelled') return { text: `A TV não confirmou a instalação de ${name}. Confira nela ou peça outro código.`, tone: 'bad' }
  return { text: `${name} conferido e enviado. Esperando a TV instalar…`, tone: 'wait' }
}

const TONE = {
  wait: 'border-violet-400/25 bg-violet-500/10 text-violet-100',
  ok: 'border-emerald-400/20 bg-emerald-500/10 text-emerald-200',
  bad: 'border-amber-400/25 bg-amber-500/10 text-amber-100',
}

export default function AddonTvForm({ disabled }: { disabled: boolean }) {
  const [code, setCode] = useState('')
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [configureUrl, setConfigureUrl] = useState<string | null>(null)
  const [sent, setSent] = useState<Sent | null>(null)

  const urlInput = useRef<HTMLInputElement>(null)

  // O QR da TV abre a PWA com o código; falta só colar a URL. O foco traz este
  // quadro para a vista: o primeiro campo da tela instala no servidor, não na TV.
  useEffect(() => {
    const pull = () => {
      const scanned = takeTvCode()
      if (!scanned) return
      setCode(scanned)
      urlInput.current?.focus()
    }
    pull()
    window.addEventListener(ADDON_LINK_EVENT, pull)
    return () => window.removeEventListener(ADDON_LINK_EVENT, pull)
  }, [])

  // Uma consulta por vez, até a TV terminar ou o prazo dela acabar.
  useEffect(() => {
    if (sent?.status !== 'received') return undefined
    let active = true
    const timer = setTimeout(() => {
      fetchAddonPairStatus(sent.receipt)
        .then(({ status, error }) => ({ status, error }))
        // Queda de rede não é resposta da TV: insiste até o prazo.
        .catch(() => ({ status: Date.now() < sent.until ? 'received' as const : 'expired' as const, error: '' }))
        .then(next => { if (active) setSent({ ...sent, ...next }) })
    }, sent.every)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [sent])

  const ready = normalizeTvCode(code).length === CODE_LENGTH && url.trim() !== ''

  const submit = async () => {
    if (!ready) return
    setBusy(true)
    setError(null)
    setConfigureUrl(null)
    setSent(null)
    try {
      const res = await sendAddonToTv(normalizeTvCode(code), url.trim())
      if (!res.ok) {
        // O código continua valendo: dá para corrigir a URL e enviar de novo.
        setError(res.error)
        setConfigureUrl(res.configure_url ?? null)
        return
      }
      setSent({
        receipt: res.receipt,
        name: res.addon.name,
        every: res.poll_seconds * 1000,
        until: Date.now() + res.expires_in * 1000,
        status: res.status,
        error: '',
      })
      setCode('')
      setUrl('')
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const result = sent && outcome(sent)

  return (
    <form aria-label="Enviar addon para a TV" className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.02] p-3" onSubmit={event => { event.preventDefault(); void submit() }}>
      <div className="space-y-1">
        <h3 className="flex items-center gap-2 text-sm font-bold text-ink-100"><Tv size={16} aria-hidden="true" />Enviar para a TV</h3>
        <p className="text-xs leading-relaxed text-ink-500">
          Na TV ligada a este servidor, abra Addons e escolha instalar por código. Digite aqui o código que
          ela mostrar e o endereço do addon.
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className={`${LABEL} w-32`}>
          Código da TV
          <input value={code} maxLength={12} autoComplete="off" autoCapitalize="characters" spellCheck={false} placeholder="KTR 4X9" onChange={event => setCode(event.target.value)} className={`${FIELD} font-mono uppercase`} />
        </label>
        <label className={`${LABEL} min-w-[14rem] flex-1`}>
          Endereço para enviar
          <input ref={urlInput} value={url} maxLength={4096} type="url" inputMode="url" autoComplete="off" spellCheck={false} placeholder="https://…/manifest.json" onChange={event => setUrl(event.target.value)} className={FIELD} />
        </label>
        <button type="submit" disabled={disabled || busy || !ready} className="min-h-11 rounded-lg bg-violet-500 px-4 text-sm font-bold text-white transition hover:bg-violet-400 disabled:opacity-50">
          {busy ? 'Conferindo…' : 'Enviar para a TV'}
        </button>
      </div>
      {error && <p role="alert" className="rounded-lg border border-red-400/20 bg-red-500/10 px-3 py-2 text-xs text-red-200">{error}</p>}
      {configureUrl && (
        <a href={configureUrl} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-2 text-xs font-bold text-violet-200 underline">
          <ExternalLink size={15} aria-hidden="true" />
          Configurar o addon no navegador
        </a>
      )}
      {result && <p role="status" className={`rounded-lg border px-3 py-2 text-xs ${TONE[result.tone]}`}>{result.text}</p>}
    </form>
  )
}
