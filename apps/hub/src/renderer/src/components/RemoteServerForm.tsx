import { useEffect, useRef, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { cancelPlexLogin, fetchPlexLogin, startPlexLogin, testRemoteServer } from '@/api/client'
import type { PlexLogin, PlexLoginStatus, RemoteCredential, RemoteServerInfo, RemoteServerInput } from '@/api/client'

// ADD-10: Jellyfin/Emby, Plex e pasta WebDAV do usuário. O mesmo quadro serve
// para conectar e para entrar de novo num servidor que recusou a credencial. A
// senha e o endereço não voltam do servidor depois de salvos.

const FIELD = 'min-h-11 rounded-lg border border-white/10 bg-black/30 px-3 text-sm font-normal normal-case tracking-normal text-ink-100 outline-none focus:border-violet-400/50 focus:ring-2 focus:ring-violet-400/20'
const LABEL = 'flex min-w-[12rem] flex-1 flex-col gap-1 text-[11px] font-bold uppercase tracking-wider text-ink-500'
const SECONDARY = 'min-h-11 rounded-lg border border-white/15 px-4 text-sm font-bold text-ink-100 transition hover:bg-white/10 disabled:opacity-50'

type Kind = RemoteServerInfo['kind']
type Access = 'password' | 'key'
type Login = PlexLogin & PlexLoginStatus

const KINDS = [['jellyfin', 'Jellyfin / Emby'], ['plex', 'Plex'], ['webdav', 'WebDAV']] as const
const PLACEHOLDER = { jellyfin: 'https://jellyfin.exemplo.com', webdav: 'https://nuvem.exemplo.com/dav/Videos/' }

interface Props {
  disabled: boolean
  busy: boolean
  /** Servidor guardado que precisa de credencial nova; sem ele, conecta um novo. */
  known?: { kind: Kind; name: string }
  /** Devolve `true` quando deu certo: o quadro fecha. */
  onSubmit: (credential: RemoteCredential, server: RemoteServerInput) => Promise<boolean>
  onClose: () => void
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export default function RemoteServerForm({ disabled, busy, known, onSubmit, onClose }: Props) {
  const [chosenKind, setKind] = useState<Kind>('jellyfin')
  const kind = known?.kind ?? chosenKind
  const [access, setAccess] = useState<Access>('password')
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [secret, setSecret] = useState('')
  const [login, setLogin] = useState<Login | null>(null)
  const [plexServer, setPlexServer] = useState('')
  const [checking, setChecking] = useState(false)
  const [note, setNote] = useState<{ text: string; ok: boolean } | null>(null)

  // Fechar o quadro ou trocar de serviço cancela o código que ninguém digitou.
  const openFlow = useRef('')
  const dropLogin = () => {
    if (openFlow.current) void cancelPlexLogin(openFlow.current).catch(() => { /* vence sozinho */ })
    openFlow.current = ''
  }
  useEffect(() => dropLogin, [])

  // Uma consulta por vez, até o código valer, vencer ou ser cancelado.
  useEffect(() => {
    if (login?.status !== 'waiting') return undefined
    let active = true
    const timer = setTimeout(() => {
      fetchPlexLogin(login.flow)
        .then(({ status, servers }) => {
          if (!active) return
          setLogin({ ...login, status, servers })
          setPlexServer(servers[0]?.id ?? '')
        })
        // Queda de rede não vence o código: pergunta de novo.
        .catch(() => { if (active) setLogin({ ...login }) })
    }, login.poll_seconds * 1000)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [login])

  const requestCode = async () => {
    dropLogin()
    setNote(null)
    setChecking(true)
    try {
      const started = await startPlexLogin()
      openFlow.current = started.flow
      setLogin({ ...started, status: 'waiting', servers: [] })
    } catch (e) {
      setLogin(null)
      setNote({ text: message(e), ok: false })
    } finally {
      setChecking(false)
    }
  }

  const user = username.trim()
  const key = secret.trim()
  const credential: RemoteCredential | null = kind === 'plex'
    ? login?.status === 'authorized' && plexServer ? { flow: login.flow, server: plexServer } : null
    : access === 'key'
      ? !key ? null : kind === 'webdav' ? { token: key } : { api_key: key, ...(user ? { username: user } : {}) }
      // Pasta WebDAV pública não pede usuário; no Jellyfin a senha pode ser vazia.
      : user || kind === 'webdav' ? { username: user, password } : null
  const ready = credential && (known || (name.trim() && (kind === 'plex' || url.trim())))
  const server = (found: RemoteCredential): RemoteServerInput => ({
    kind,
    name: known?.name ?? name.trim(),
    ...(kind === 'plex' ? {} : { url: url.trim() }),
    ...found,
  })

  const test = async () => {
    if (!credential) return
    setChecking(true)
    setNote(null)
    try {
      const { server: found } = await testRemoteServer(server(credential))
      const libraries = found.libraries.length ? `: ${found.libraries.join(', ')}` : ''
      setNote({ text: `${[found.product, found.version].filter(Boolean).join(' ')} respondeu${libraries}.`, ok: true })
    } catch (e) {
      setNote({ text: message(e), ok: false })
    } finally {
      setChecking(false)
    }
  }

  const submit = async () => {
    if (!credential || !ready) return
    setNote(null)
    if (await onSubmit(credential, server(credential))) {
      openFlow.current = ''
      onClose()
    }
  }

  const title = known ? `Entrar de novo em ${known.name}` : 'Conectar servidor'
  return (
    <form className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.02] p-3" aria-label={title} onSubmit={event => { event.preventDefault(); void submit() }}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-xs font-black uppercase tracking-wider text-ink-200">{title}</h3>
        {!known && (
          <div role="radiogroup" aria-label="Tipo de servidor" className="ml-auto flex flex-wrap rounded-lg border border-white/10 p-0.5 text-xs">
            {KINDS.map(([value, label]) => (
              <button key={value} type="button" role="radio" aria-checked={kind === value} onClick={() => { dropLogin(); setLogin(null); setNote(null); setKind(value) }} className={`rounded-md px-3 py-1.5 font-bold transition touch:min-h-11 ${kind === value ? 'bg-violet-500 text-white' : 'text-ink-400 hover:text-ink-100'}`}>{label}</button>
            ))}
          </div>
        )}
      </div>
      <p className="text-xs leading-relaxed text-ink-500">
        {kind === 'webdav'
          ? 'Os vídeos da pasta viram filmes e séries pelo nome do arquivo. O servidor lê a pasta agora e a relê a cada 12 horas.'
          : 'Os filmes e as séries das suas bibliotecas aparecem no Cinema, e o ponto em que você parou volta para o servidor.'}
        {' '}Servidor na rede local, ou em http, precisa ser liberado antes em <span className="font-mono">STREAMWORKS_ADDON_ALLOWED_HOSTS</span>.
      </p>

      <div className="flex flex-wrap items-end gap-2">
        {!known && (
          <label className={LABEL}>
            Nome do servidor
            <input value={name} maxLength={60} autoComplete="off" onChange={event => setName(event.target.value)} placeholder="Ex.: Casa" className={FIELD} />
          </label>
        )}
        {!known && kind !== 'plex' && (
          <label className={`${LABEL} min-w-[16rem]`}>
            Endereço do servidor
            <input value={url} maxLength={1000} type="url" inputMode="url" autoComplete="off" spellCheck={false} onChange={event => setUrl(event.target.value)} placeholder={PLACEHOLDER[kind]} className={FIELD} />
          </label>
        )}
        {kind !== 'plex' && (
          <>
            <label className={LABEL}>
              Entrar com
              <select value={access} onChange={event => setAccess(event.target.value as Access)} className={FIELD}>
                <option value="password">Usuário e senha</option>
                <option value="key">{kind === 'webdav' ? 'Token' : 'Chave de API'}</option>
              </select>
            </label>
            {(access === 'password' || kind === 'jellyfin') && (
              <label className={LABEL}>
                {access === 'key' ? 'Usuário da chave' : 'Usuário do servidor'}
                <input value={username} maxLength={200} autoComplete="off" autoCapitalize="none" spellCheck={false} onChange={event => setUsername(event.target.value)} placeholder={access === 'key' ? 'Se houver mais de um' : undefined} className={FIELD} />
              </label>
            )}
            {access === 'password'
              ? (
                <label className={LABEL}>
                  Senha do servidor
                  <input value={password} maxLength={200} type="password" autoComplete="new-password" onChange={event => setPassword(event.target.value)} className={FIELD} />
                </label>
              )
              : (
                <label className={LABEL}>
                  {kind === 'webdav' ? 'Token de acesso' : 'Chave'}
                  <input value={secret} maxLength={512} type="password" autoComplete="new-password" onChange={event => setSecret(event.target.value)} className={FIELD} />
                </label>
              )}
          </>
        )}
      </div>

      {kind === 'plex' && (
        <div className="space-y-2 rounded-xl border border-violet-400/25 bg-violet-500/10 p-3 text-xs leading-relaxed text-violet-100">
          {login?.status === 'waiting' && (
            <div role="status" className="space-y-2">
              <p>Abra a página do Plex, entre na sua conta e digite o código:</p>
              <p className="font-mono text-2xl font-black tracking-[0.3em]">{login.code}</p>
              <a href={login.link} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-2 font-bold underline"><ExternalLink size={15} aria-hidden="true" />Abrir plex.tv/link</a>
              <p className="text-violet-100/80">Esperando a confirmação…</p>
            </div>
          )}
          {login?.status === 'expired' && <p role="status">O código venceu. Gere outro para continuar.</p>}
          {login?.status === 'authorized' && login.servers.length === 0 && <p role="status">Esta conta do Plex não tem servidor.</p>}
          {login?.status === 'authorized' && login.servers.length > 0 && (
            <label className={LABEL}>
              Servidor da conta
              <select value={plexServer} onChange={event => setPlexServer(event.target.value)} className={FIELD}>
                {login.servers.map(item => <option key={item.id} value={item.id}>{item.owned ? item.name : `${item.name} (compartilhado)`}</option>)}
              </select>
            </label>
          )}
          {login?.status === 'waiting'
            ? <button type="button" onClick={() => { dropLogin(); setLogin(null) }} className={SECONDARY}>Cancelar código</button>
            : <button type="button" disabled={disabled || checking} onClick={() => void requestCode()} className={SECONDARY}>{login ? 'Gerar outro código' : 'Gerar código do Plex'}</button>}
        </div>
      )}

      {note && <p role={note.ok ? 'status' : 'alert'} className={`rounded-lg border px-3 py-2 text-xs ${note.ok ? 'border-emerald-400/20 bg-emerald-500/10 text-emerald-200' : 'border-red-400/20 bg-red-500/10 text-red-200'}`}>{note.text}</p>}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={disabled || busy || checking || !ready} className="min-h-11 rounded-lg bg-violet-500 px-4 text-sm font-bold text-white transition hover:bg-violet-400 disabled:opacity-50">
          {busy ? 'Conectando…' : known ? 'Entrar' : 'Conectar'}
        </button>
        {!known && <button type="button" disabled={disabled || busy || checking || !ready} onClick={() => void test()} className={SECONDARY}>{checking && kind !== 'plex' ? 'Testando…' : 'Testar'}</button>}
        <button type="button" onClick={onClose} className={SECONDARY}>Fechar</button>
      </div>
    </form>
  )
}
