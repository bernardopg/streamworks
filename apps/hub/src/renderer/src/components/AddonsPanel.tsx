import { useCallback, useEffect, useState } from 'react'
import { ArrowDown, ArrowUp, ExternalLink, KeyRound, PlugZap, Puzzle, RefreshCw, Server, Settings2, Trash2 } from 'lucide-react'
import { addRemoteServer, configureAddon, createAddonList, fetchAddons, installAddon, loginRemoteServer, refreshAddon, removeAddon, testRemoteServer, updateAddon } from '@/api/client'
import type { AddonListInfo, AddonRecord, RemoteServerInfo } from '@/api/client'
import AddonListForm from './AddonListForm'
import AddonTvForm from './AddonTvForm'
import AcestreamPanel from './AcestreamPanel'
import RemoteServerForm from './RemoteServerForm'
import DebridPanel from './DebridPanel'
import { deferEffect } from '@/lib/deferEffect'
import { ADDON_LINK_EVENT, takeAddonLink } from '@/lib/addonLink'

// ADD-04: addon é um serviço HTTP que o usuário instala por URL (protocolo do
// Stremio). O servidor guarda a URL; esta tela só vê nome, estado e saúde.

const HEALTH: Record<AddonRecord['health'], { label: string; tone: string }> = {
  ok: { label: 'Respondendo', tone: 'border-emerald-400/30 bg-emerald-500/10 text-emerald-200' },
  degraded: { label: 'Com falhas', tone: 'border-amber-400/30 bg-amber-500/10 text-amber-200' },
  paused: { label: 'Em pausa', tone: 'border-red-400/30 bg-red-500/10 text-red-200' },
}

const RESOURCE_LABEL: Record<string, string> = {
  catalog: 'catálogo',
  meta: 'fichas',
  stream: 'streams',
  subtitles: 'legendas',
}

const LIST_KIND: Record<AddonListInfo['kind'], string> = { m3u: 'Lista M3U', xtream: 'Conta Xtream', file: 'Arquivo enviado', saimo: 'Lista do Saimo', fast: 'Canais FAST', stalker: 'Portal Stalker' }

const SERVER_KIND: Record<RemoteServerInfo['kind'], string> = { jellyfin: 'Jellyfin / Emby', plex: 'Plex', webdav: 'WebDAV' }
const ICON_BUTTON = 'flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 text-ink-300 transition hover:bg-white/10 disabled:opacity-30 touch:h-11 touch:w-11'

function listSummary(info: AddonListInfo): string {
  const parts = [
    [info.live, 'canal', 'canais'],
    [info.movies, 'filme', 'filmes'],
    [info.series, 'série', 'séries'],
  ] as const
  const counts = parts.filter(([count]) => count > 0).map(([count, one, many]) => `${count.toLocaleString('pt-BR')} ${count === 1 ? one : many}`)
  if (info.guide) counts.push('com guia')
  if (info.catchup) counts.push(`${info.catchup.toLocaleString('pt-BR')} ${info.catchup === 1 ? 'canal' : 'canais'} com programas anteriores`)
  return counts.join(' · ')
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export default function AddonsPanel({ backendReady }: { backendReady: boolean }) {
  const [addons, setAddons] = useState<AddonRecord[]>([])
  const [lists, setLists] = useState<Record<string, AddonListInfo>>({})
  const [servers, setServers] = useState<Record<string, RemoteServerInfo>>({})
  // Quadro de servidor aberto: '' conecta um novo; um id entra de novo nele.
  const [serverForm, setServerForm] = useState<string | null>(null)
  const [limit, setLimit] = useState(32)
  const [url, setUrl] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState(false)
  // Página de configuração do addon: vai como link (abre no navegador do
  // sistema), nunca dentro do app. `needed` = a instalação esperou por ela.
  const [configure, setConfigure] = useState<{ url: string; name?: string; needed: boolean } | null>(null)

  const load = useCallback(async () => {
    if (!backendReady) return
    try {
      const res = await fetchAddons()
      setAddons(res.addons ?? [])
      setLists(res.lists ?? {})
      setServers(res.servers ?? {})
      setLimit(res.limits?.addons ?? 32)
      setLoaded(true)
    } catch (e) {
      setError(message(e))
    }
  }, [backendReady])

  useEffect(() => deferEffect(load), [load])

  // Link de instalação (rota `#/install-addon/…` ou `streamworks://addon`):
  // preenche o campo; instalar continua sendo um toque do usuário.
  useEffect(() => {
    const pull = () => {
      const link = takeAddonLink()
      if (!link) return
      setUrl(link)
      setConfigure(null)
      setNotice('Link de addon recebido. Confira o endereço e toque em Instalar.')
    }
    pull()
    window.addEventListener(ADDON_LINK_EVENT, pull)
    return () => window.removeEventListener(ADDON_LINK_EVENT, pull)
  }, [])

  const run = async (action: () => Promise<{ ok: boolean; error?: string }>, done?: string) => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await action()
      if (!res.ok) throw new Error(res.error ?? 'O servidor recusou o pedido')
      if (done) setNotice(done)
      await load()
      return true
    } catch (e) {
      setError(message(e))
      return false
    } finally {
      setBusy(false)
    }
  }

  const install = async () => {
    const target = url.trim()
    if (!target) return
    setConfigure(null)
    let needsConfiguration = false
    const done = await run(async () => {
      const res = await installAddon(target)
      if (!res.ok && res.configure_url) {
        needsConfiguration = true
        setConfigure({ url: res.configure_url, needed: true })
        return { ok: true }
      }
      return res
    })
    if (!done) return
    setUrl('')
    if (!needsConfiguration) setNotice('Addon instalado.')
  }

  const openConfigure = async (addon: AddonRecord) => {
    setConfigure(null)
    await run(async () => {
      const res = await configureAddon(addon.id)
      if (res.ok && res.configure_url) setConfigure({ url: res.configure_url, name: addon.name, needed: false })
      return res
    })
  }

  const testServer = (addon: AddonRecord) => run(async () => {
    const res = await testRemoteServer({ id: addon.id })
    setNotice(`${addon.name} respondeu: ${[res.server.product, res.server.version].filter(Boolean).join(' ')}.`)
    return res
  })

  return (
    <div className="max-w-3xl space-y-5">
      <div className="space-y-2 text-xs leading-relaxed text-ink-500">
        <p>
          Addon é um serviço na internet que acrescenta catálogos, fichas, streams e legendas.
          Cole a URL do manifesto de um addon compatível com o protocolo do Stremio.
          Os títulos aparecem no Cinema.
        </p>
        <p className="rounded-xl border border-amber-300/20 bg-amber-300/[0.06] p-3 text-amber-100/90">
          O StreamWorks não distribui nem recomenda addons. O que um addon entrega é responsabilidade
          de quem o instalou. O addon vê o endereço IP deste servidor e o título que você consulta.
        </p>
      </div>

      <form className="flex flex-wrap items-end gap-2" onSubmit={event => { event.preventDefault(); void install() }}>
        <label className="flex min-w-[16rem] flex-1 flex-col gap-1 text-[11px] font-bold uppercase tracking-wider text-ink-500">
          URL do addon
          <input
            value={url}
            maxLength={4096}
            type="url"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            onChange={event => setUrl(event.target.value)}
            placeholder="https://…/manifest.json"
            className="min-h-11 rounded-lg border border-white/10 bg-black/30 px-3 text-sm font-normal normal-case tracking-normal text-ink-100 outline-none focus:border-violet-400/50 focus:ring-2 focus:ring-violet-400/20"
          />
        </label>
        <button
          type="submit"
          disabled={busy || !url.trim() || !backendReady || addons.length >= limit}
          className="min-h-11 rounded-lg bg-violet-500 px-4 text-sm font-bold text-white transition hover:bg-violet-400 disabled:opacity-50"
        >
          {busy ? 'Aguarde…' : 'Instalar'}
        </button>
      </form>

      <AddonListForm
        disabled={!backendReady || addons.length >= limit}
        busy={busy}
        onSubmit={input => run(() => createAddonList(input), input.kind === 'fast' ? 'Canais adicionados.' : input.kind === 'xtream' ? 'Conta adicionada.' : input.kind === 'stalker' ? 'Portal adicionado, ainda desligado. Marque Habilitado no cartão dele para usar.' : input.kind === 'file' ? 'Lista enviada.' : 'Lista adicionada.')}
      />

      {serverForm === ''
        ? (
          <RemoteServerForm
            disabled={!backendReady || addons.length >= limit}
            busy={busy}
            onSubmit={(_credential, server) => run(() => addRemoteServer(server), 'Servidor conectado. As bibliotecas estão no Cinema.')}
            onClose={() => setServerForm(null)}
          />
        )
        : (
          <button type="button" disabled={!backendReady || addons.length >= limit} onClick={() => setServerForm('')} className="flex min-h-11 w-full items-center gap-2 rounded-2xl border border-white/10 bg-white/[0.02] px-3 text-left text-xs font-black uppercase tracking-wider text-ink-200 transition hover:bg-white/[0.06] disabled:opacity-50">
            <Server size={16} aria-hidden="true" />
            Conectar Jellyfin, Emby, Plex ou WebDAV
          </button>
        )}

      <AddonTvForm disabled={!backendReady} />

      <DebridPanel backendReady={backendReady} />

      <AcestreamPanel backendReady={backendReady} />

      {configure && (
        <div role="status" className="space-y-2 rounded-xl border border-violet-400/25 bg-violet-500/10 p-3 text-xs leading-relaxed text-violet-100">
          <p className="font-bold">
            {configure.needed ? 'Este addon precisa ser configurado antes.' : `Configurar ${configure.name}`}
          </p>
          <p className="text-violet-100/80">
            A página do addon abre no navegador. Depois de salvar, copie a URL do manifesto que ela gerar
            (links <span className="font-mono">stremio://</span> também valem), cole no campo acima e toque em Instalar
            {configure.needed ? '.' : ': a URL nova substitui a configuração atual.'}
          </p>
          <a
            href={configure.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-violet-500 px-4 text-sm font-bold text-white transition hover:bg-violet-400"
          >
            <ExternalLink size={15} aria-hidden="true" />
            Abrir página de configuração
          </a>
        </div>
      )}
      {error && <p role="alert" className="rounded-lg border border-red-400/20 bg-red-500/10 px-3 py-2 text-xs text-red-200">{error}</p>}
      {notice && <p role="status" className="rounded-lg border border-emerald-400/20 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">{notice}</p>}

      {loaded && addons.length === 0 && (
        <div className="flex flex-col items-center gap-2 rounded-2xl border border-dashed border-white/10 px-4 py-10 text-center">
          <Puzzle size={26} className="text-ink-500" />
          <p className="text-sm font-bold text-ink-200">Nenhum addon instalado</p>
          <p className="text-xs text-ink-500">Instale o primeiro pela URL acima.</p>
        </div>
      )}

      <ul className="space-y-2" aria-label="Addons instalados">
        {addons.map((addon, index) => {
          const health = HEALTH[addon.health] ?? HEALTH.ok
          const hiddenAdult = addon.adult && !addon.adult_allowed
          const list = lists[addon.id]
          const server = servers[addon.id]
          return (
            <li key={addon.id} className={`rounded-2xl border border-white/10 bg-white/[0.03] p-3 transition ${addon.enabled ? '' : 'opacity-60'}`}>
              <div className="flex flex-wrap items-start gap-3">
                <div className="flex h-11 w-11 flex-shrink-0 items-center justify-center overflow-hidden rounded-xl border border-white/10 bg-black/40">
                  {addon.logo
                    ? <img src={addon.logo} alt="" loading="lazy" className="h-full w-full object-contain" />
                    : <Puzzle size={20} className="text-ink-500" />}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="truncate text-sm font-black text-ink-50">{addon.name}</h3>
                    {list
                      ? <span className="rounded-full border border-violet-400/30 bg-violet-500/10 px-2 py-0.5 text-[10px] font-bold text-violet-200">{LIST_KIND[list.kind] ?? 'Lista'}</span>
                      : server
                        ? <span className="rounded-full border border-violet-400/30 bg-violet-500/10 px-2 py-0.5 text-[10px] font-bold text-violet-200">{SERVER_KIND[server.kind] ?? 'Servidor'}</span>
                        : <span className="font-mono text-[10px] text-ink-500">v{addon.version}</span>}
                    <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${health.tone}`}>{health.label}</span>
                    {list?.kind === 'stalker' && <span className="rounded-full border border-amber-400/30 bg-amber-500/10 px-2 py-0.5 text-[10px] font-bold text-amber-200">Experimental</span>}
                    {addon.p2p && <span className="rounded-full border border-sky-400/30 bg-sky-500/10 px-2 py-0.5 text-[10px] font-bold text-sky-200" title="Entrega torrents: o IP do servidor entra no enxame">P2P</span>}
                    {addon.adult && <span className="rounded-full border border-pink-400/30 bg-pink-500/10 px-2 py-0.5 text-[10px] font-bold text-pink-200">Adulto</span>}
                  </div>
                  {list
                    ? <p className="mt-1 text-xs text-ink-400">{listSummary(list)}</p>
                    : addon.description && <p className="mt-1 line-clamp-2 text-xs text-ink-400">{addon.description}</p>}
                  {server && (
                    <p className="mt-1 text-[11px] text-ink-500">
                      {[
                        server.user && `Usuário ${server.user}`,
                        server.credential && 'credencial guardada',
                        server.progress ? 'devolve o progresso' : 'sem progresso no servidor',
                      ].filter(Boolean).join(' · ')}
                    </p>
                  )}
                  {server?.partial && <p className="mt-1 text-[11px] text-amber-200/80">A pasta passa do limite de leitura: só uma parte dos vídeos entrou.</p>}
                  {server?.error && <p className="mt-1 text-[11px] text-amber-200/80">Último teste ou leitura: {server.error}.</p>}
                  {!list && !server && (
                    <p className="mt-1 text-[11px] text-ink-500">
                      {addon.resources.map(name => RESOURCE_LABEL[name] ?? name).join(' · ')}
                      {addon.catalogs > 0 && ` · ${addon.catalogs} ${addon.catalogs === 1 ? 'fileira' : 'fileiras'}`}
                    </p>
                  )}
                  {list?.error && <p className="mt-1 text-[11px] text-amber-200/80">Não foi possível reler a lista: {list.error}. O conteúdo anterior continua valendo.</p>}
                  {addon.health !== 'ok' && addon.last_error_message && (
                    <p className="mt-1 text-[11px] text-amber-200/80">Última falha: {addon.last_error_message}.</p>
                  )}
                  {hiddenAdult && <p className="mt-1 text-[11px] text-pink-200/80">Oculto até você liberar conteúdo adulto.</p>}
                </div>
                <div className="flex flex-wrap items-center gap-1">
                  <button type="button" aria-label={`Subir ${addon.name}`} disabled={busy || index === 0} onClick={() => void run(() => updateAddon(addon.id, { position: index - 1 }))} className="flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 text-ink-300 transition hover:bg-white/10 disabled:opacity-30 touch:h-11 touch:w-11"><ArrowUp size={15} /></button>
                  <button type="button" aria-label={`Descer ${addon.name}`} disabled={busy || index === addons.length - 1} onClick={() => void run(() => updateAddon(addon.id, { position: index + 1 }))} className="flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 text-ink-300 transition hover:bg-white/10 disabled:opacity-30 touch:h-11 touch:w-11"><ArrowDown size={15} /></button>
                  {addon.configurable && !list && (
                    <button type="button" aria-label={`Configurar ${addon.name}`} disabled={busy} onClick={() => void openConfigure(addon)} className="flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 text-ink-300 transition hover:bg-white/10 disabled:opacity-30 touch:h-11 touch:w-11"><Settings2 size={15} /></button>
                  )}
                  {server && (
                    <>
                      <button type="button" aria-label={`Testar ${addon.name}`} disabled={busy} onClick={() => void testServer(addon)} className={ICON_BUTTON}><PlugZap size={15} /></button>
                      <button type="button" aria-label={`Entrar de novo em ${addon.name}`} disabled={busy} onClick={() => setServerForm(addon.id)} className={ICON_BUTTON}><KeyRound size={15} /></button>
                    </>
                  )}
                  <button type="button" aria-label={`Atualizar ${addon.name}`} disabled={busy} onClick={() => void run(() => refreshAddon(addon.id), list ? 'Lista relida.' : server ? 'Bibliotecas relidas.' : 'Manifesto atualizado.')} className="flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 text-ink-300 transition hover:bg-white/10 disabled:opacity-30 touch:h-11 touch:w-11"><RefreshCw size={15} /></button>
                  <button type="button" aria-label={`Remover ${addon.name}`} disabled={busy} onClick={() => void run(() => removeAddon(addon.id), list ? 'Lista removida, com a credencial.' : server ? 'Servidor removido, com a credencial.' : 'Addon removido.')} className="flex h-9 w-9 items-center justify-center rounded-lg border border-red-400/20 text-red-300 transition hover:bg-red-500/10 disabled:opacity-30 touch:h-11 touch:w-11"><Trash2 size={15} /></button>
                </div>
              </div>
              {server && serverForm === addon.id && (
                <div className="mt-3">
                  <RemoteServerForm
                    disabled={!backendReady}
                    busy={busy}
                    known={{ kind: server.kind, name: addon.name }}
                    onSubmit={credential => run(() => loginRemoteServer(addon.id, credential), 'Credencial trocada.')}
                    onClose={() => setServerForm(null)}
                  />
                </div>
              )}
              <div className="mt-3 flex flex-wrap gap-4 border-t border-white/5 pt-3 text-xs text-ink-300">
                <label className="flex cursor-pointer items-center gap-2">
                  <input type="checkbox" checked={addon.enabled} disabled={busy} onChange={event => void run(() => updateAddon(addon.id, { enabled: event.target.checked }))} className="h-4 w-4 accent-violet-500" />
                  Habilitado
                </label>
                {addon.adult && (
                  <label className="flex cursor-pointer items-center gap-2">
                    <input type="checkbox" checked={addon.adult_allowed} disabled={busy} onChange={event => void run(() => updateAddon(addon.id, { adult_allowed: event.target.checked }))} className="h-4 w-4 accent-pink-500" />
                    Liberar conteúdo adulto
                  </label>
                )}
              </div>
            </li>
          )
        })}
      </ul>
      {addons.length > 0 && <p className="text-[11px] text-ink-500">{addons.length} de {limit} addons. A ordem da lista define quem responde primeiro.</p>}
    </div>
  )
}
