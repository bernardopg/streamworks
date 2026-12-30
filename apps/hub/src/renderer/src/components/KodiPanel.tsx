import { Check, X } from 'lucide-react'
import { useState, useEffect, useCallback } from 'react'
import { fetchKodiStatus, apiKodiSetup, apiKodiInstallAddon, apiKodiInstallInputstreams } from '@/api/client'
import type { KodiStatus } from '@/types'
import { deferEffect } from '@/lib/deferEffect'
import { useFlatpak } from './FlatpakNotice'

function StatusBadge({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-black uppercase tracking-wider ${
      ok
        ? 'border-emerald-400/20 bg-emerald-400/8 text-emerald-300'
        : 'border-red-400/20 bg-red-400/8 text-red-300'
    }`}>
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? 'bg-emerald-300' : 'bg-red-400'}`} />
      {label}
    </span>
  )
}

interface Props {
  backendReady: boolean
}

export default function KodiPanel({ backendReady }: Props) {
  const flatpak = useFlatpak()
  const [status, setStatus] = useState<KodiStatus | null>(null)
  const [loading, setLoading] = useState(false)
  const [actionMsg, setActionMsg] = useState<{ text: string; ok: boolean } | null>(null)
  const [epgUrl, setEpgUrl] = useState('')
  const [useRemote, setUseRemote] = useState(false)

  const refresh = useCallback(async () => {
    if (!backendReady) return
    try {
      const res = await fetchKodiStatus()
      if (res.ok && res.kodi) setStatus(res.kodi)
    } catch { /* backend not ready */ }
  }, [backendReady])

  useEffect(() => deferEffect(refresh), [refresh])

  const withFeedback = useCallback(async (action: () => Promise<{ ok: boolean; message?: string; kodi?: KodiStatus }>) => {
    setLoading(true)
    setActionMsg(null)
    try {
      const res = await action()
      setActionMsg({ text: res.message ?? (res.ok ? 'Concluído' : 'Falhou'), ok: res.ok })
      if (res.kodi) setStatus(res.kodi)
      else await refresh()
    } catch (err) {
      setActionMsg({ text: err instanceof Error ? err.message : 'Erro inesperado', ok: false })
    } finally {
      setLoading(false)
    }
  }, [refresh])

  const kodiBinary = status?.kodi_binary
  const pvrInstalled = status?.pvr_iptvsimple === 'installed'
  const missingInputstreams = status?.missing_inputstreams ?? []
  const inputstreamsOk = missingInputstreams.length === 0

  // A pasta ~/.kodi do sandbox é descartável: configurar aqui diria "salvo" e
  // perderia tudo ao fechar o Hub.
  if (flatpak) {
    return (
      <p className="rounded-xl border border-amber-400/15 bg-amber-400/5 p-3 text-xs text-amber-200">
        Instalado por Flatpak, o Hub não alcança o Kodi do sistema. Para configurar o Kodi, use o pacote AppImage, deb, rpm ou AUR.
      </p>
    )
  }

  return (
    <div className="space-y-4">
      {/* Status summary */}
      {status === null && backendReady ? (
        <div className="flex flex-wrap gap-2" aria-hidden="true">
          {[1, 2, 3].map(i => <div key={i} className="skeleton h-6 w-32 rounded-full" />)}
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <StatusBadge ok={Boolean(kodiBinary)} label={kodiBinary ? 'kodi instalado' : 'kodi não encontrado'} />
          <StatusBadge ok={pvrInstalled} label={pvrInstalled ? 'pvr.iptvsimple ok' : 'pvr.iptvsimple ausente'} />
          <StatusBadge ok={inputstreamsOk} label={inputstreamsOk ? 'inputstreams ok' : `${missingInputstreams.length} inputstream(s) faltando`} />
        </div>
      )}

      {/* Missing inputstreams detail */}
      {missingInputstreams.length > 0 && (
        <div className="rounded-xl border border-amber-400/15 bg-amber-400/5 p-3 text-[11px] text-amber-300">
          <div className="mb-1 font-bold">Inputstreams ausentes:</div>
          <ul className="list-disc pl-4 space-y-0.5">
            {missingInputstreams.map(id => <li key={id} className="font-mono">{id}</li>)}
          </ul>
        </div>
      )}

      {/* Config options */}
      <div className="space-y-2">
        <label className="flex min-h-11 items-center gap-2.5 text-[11px] text-ink-400 cursor-pointer">
          <input
            type="checkbox"
            checked={useRemote}
            onChange={e => setUseRemote(e.target.checked)}
            className="h-5 w-5 flex-shrink-0 accent-violet-500"
          />
          Usar playlist via StreamWorks HTTP (remoto)
        </label>

        <div className="flex items-center gap-2">
          <input
            type="url"
            value={epgUrl}
            onChange={e => setEpgUrl(e.target.value)}
            placeholder="URL do EPG (opcional)"
            className="min-h-11 flex-1 rounded-lg border border-white/10 bg-white/5 px-3 text-[11px] text-ink-200 placeholder:text-ink-500 focus:border-violet-400/40 focus:outline-none"
          />
        </div>
      </div>

      {/* Actions */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <button
          disabled={loading || !backendReady}
          onClick={() => void withFeedback(() => apiKodiSetup({
            remote: useRemote,
            epg_url: epgUrl || undefined,
          }))}
          className="flex min-h-11 items-center justify-center gap-2 rounded-xl border border-violet-400/20 bg-violet-400/8 px-3 py-2.5 text-[11px] font-bold text-violet-200 transition hover:bg-violet-400/15 disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
          title="Configura settings.xml do pvr.iptvsimple e abre o Kodi"
        >
          &#9654; Configurar e abrir Kodi
        </button>

        <button
          disabled={loading || !backendReady}
          onClick={() => void withFeedback(() => apiKodiInstallAddon())}
          className="flex min-h-11 items-center justify-center gap-2 rounded-xl border border-white/10 px-3 py-2.5 text-[11px] font-bold text-ink-300 transition hover:border-white/20 hover:text-ink-100 disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
          title="Instala pvr.iptvsimple compilado do diretório padrão"
        >
          &#11015; Instalar pvr.iptvsimple
        </button>

        <button
          disabled={loading || !backendReady}
          onClick={() => void withFeedback(() => apiKodiInstallInputstreams())}
          className="flex min-h-11 items-center justify-center gap-2 rounded-xl border border-white/10 px-3 py-2.5 text-[11px] font-bold text-ink-300 transition hover:border-white/20 hover:text-ink-100 disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
          title="Instala inputstream.ffmpegdirect, inputstream.adaptive e inputstream.rtmp"
        >
          &#11015; Instalar Inputstreams
        </button>
      </div>

      {/* Feedback message */}
      {actionMsg && (
        <div className={`flex items-center gap-1.5 rounded-xl border px-3 py-2 text-[11px] font-bold ${
          actionMsg.ok
            ? 'border-emerald-400/20 bg-emerald-400/8 text-emerald-300'
            : 'border-red-400/20 bg-red-400/8 text-red-300'
        }`}>
          {actionMsg.ok
            ? <Check size={13} className="flex-shrink-0" aria-hidden="true" />
            : <X size={13} className="flex-shrink-0" aria-hidden="true" />}
          {actionMsg.text}
        </div>
      )}

      {/* Refresh */}
      <button
        onClick={() => void refresh()}
        className="flex min-h-11 items-center text-[10px] text-ink-500 underline hover:text-ink-400 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
      >
        atualizar status
      </button>
    </div>
  )
}
