import { useState } from 'react'
import type { AddonListInput } from '@/api/client'

// ADD-09: o que todo player de IPTV aceita. A lista ou a conta do usuário
// vira um addon interno no servidor; aqui só se digita. A senha e a URL não
// voltam do servidor depois de salvas.

const FIELD = 'min-h-11 rounded-lg border border-white/10 bg-black/30 px-3 text-sm font-normal normal-case tracking-normal text-ink-100 outline-none focus:border-violet-400/50 focus:ring-2 focus:ring-violet-400/20'
const LABEL = 'flex min-w-[12rem] flex-1 flex-col gap-1 text-[11px] font-bold uppercase tracking-wider text-ink-500'

interface Props {
  disabled: boolean
  busy: boolean
  /** Devolve `true` quando a lista foi criada, para limpar os campos. */
  onSubmit: (input: AddonListInput) => Promise<boolean>
}

export default function AddonListForm({ disabled, busy, onSubmit }: Props) {
  const [kind, setKind] = useState<AddonListInput['kind']>('m3u')
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [server, setServer] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [portal, setPortal] = useState('')
  const [mac, setMac] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [guide, setGuide] = useState('')
  // Recria o <input type=file> para limpar a escolha depois de enviar.
  const [fileKey, setFileKey] = useState(0)

  const filled = name.trim() && (
    kind === 'fast' ? true : kind === 'stalker' ? portal.trim() && mac.trim() : kind === 'm3u' || kind === 'saimo' ? url.trim() : kind === 'file' ? file : server.trim() && username.trim() && password
  )

  const submit = async () => {
    if (!filled) return
    const extra = guide.trim() ? { guide: guide.trim() } : {}
    const input: AddonListInput = kind === 'm3u'
      ? { kind, name: name.trim(), url: url.trim(), ...extra }
      : kind === 'saimo'
        ? { kind, name: name.trim(), url: url.trim() }
      : kind === 'fast'
        ? { kind, name: name.trim(), provider: 'pluto' }
      : kind === 'stalker'
        ? { kind, name: name.trim(), portal: portal.trim(), mac: mac.trim() }
      : kind === 'file' && file
        ? { kind, name: name.trim(), file, ...extra }
        : { kind: 'xtream', name: name.trim(), server: server.trim(), username: username.trim(), password }
    if (await onSubmit(input)) {
      setName('')
      setUrl('')
      setServer('')
      setUsername('')
      setPassword('')
      setPortal('')
      setMac('')
      setFile(null)
      setGuide('')
      setFileKey(value => value + 1)
    }
  }

  return (
    <form className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.02] p-3" aria-label="Adicionar lista ou conta" onSubmit={event => { event.preventDefault(); void submit() }}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-xs font-black uppercase tracking-wider text-ink-200">Sua lista ou conta</h3>
        <div role="radiogroup" aria-label="Tipo" className="ml-auto flex flex-wrap rounded-lg border border-white/10 p-0.5 text-xs">
          {([['m3u', 'Lista M3U'], ['file', 'Arquivo'], ['xtream', 'Conta Xtream'], ['stalker', 'Portal Stalker'], ['saimo', 'Saimo'], ['fast', 'Pluto TV']] as const).map(([value, label]) => (
            <button key={value} type="button" role="radio" aria-checked={kind === value} onClick={() => setKind(value)} className={`rounded-md px-3 py-1.5 font-bold transition touch:min-h-11 ${kind === value ? 'bg-violet-500 text-white' : 'text-ink-400 hover:text-ink-100'}`}>{label}</button>
          ))}
        </div>
      </div>
      <p className="text-xs leading-relaxed text-ink-500">
        Canais, filmes e séries da sua lista aparecem no Cinema, em Addons, e na busca.
        {kind === 'file'
          ? ' O arquivo fica no servidor; para atualizar, envie de novo. Aceita M3U (também compactado em .gz), XSPF, PLS e JSON.'
          : ' O servidor baixa a lista agora e a relê a cada 12 horas.'}
        {kind === 'xtream' && ' O guia e os programas anteriores (catch-up) vêm do painel da conta.'}
        {kind === 'fast' && ' Os canais, os logos e o guia do Pluto TV vêm direto da origem, na região do servidor; não há endereço para colar.'}
        {kind === 'saimo' && ' Cole o endereço de canais ou o de filmes do Saimo; cada um entra como uma lista, com as fontes alternativas de cada título.'}
      </p>
      {kind === 'stalker' && (
        <p role="note" className="rounded-xl border border-amber-300/20 bg-amber-300/[0.06] p-3 text-xs leading-relaxed text-amber-100/90">
          Recurso experimental: só canais ao vivo, testado com um portal simulado. O portal entra desligado; marque
          Habilitado no cartão dele para usar. O endereço e o MAC ficam só no servidor e não voltam para esta tela.
        </p>
      )}
      <div className="flex flex-wrap items-end gap-2">
        <label className={LABEL}>
          Nome
          <input value={name} maxLength={60} autoComplete="off" onChange={event => setName(event.target.value)} placeholder="Ex.: Minha lista" className={FIELD} />
        </label>
        {kind === 'm3u' && (
          <label className={`${LABEL} min-w-[16rem]`}>
            URL da lista
            <input value={url} maxLength={2000} type="url" inputMode="url" autoComplete="off" spellCheck={false} onChange={event => setUrl(event.target.value)} placeholder="http://…/lista.m3u" className={FIELD} />
          </label>
        )}
        {kind === 'saimo' && (
          <label className={`${LABEL} min-w-[16rem]`}>
            Endereço do Saimo
            <input value={url} maxLength={2000} type="url" inputMode="url" autoComplete="off" spellCheck={false} onChange={event => setUrl(event.target.value)} placeholder="https://…pages.dev/" className={FIELD} />
          </label>
        )}
        {kind === 'file' && (
          <label className={`${LABEL} min-w-[16rem]`}>
            Arquivo da lista
            <input key={fileKey} type="file" accept=".m3u,.m3u8,.gz,.xspf,.pls,.json,.txt,audio/x-mpegurl,application/vnd.apple.mpegurl,application/gzip,application/xspf+xml,audio/x-scpls,application/json,text/plain" onChange={event => setFile(event.target.files?.[0] ?? null)} className={`${FIELD} py-2 file:mr-3 file:rounded-md file:border-0 file:bg-white/10 file:px-2 file:py-1 file:text-ink-100`} />
          </label>
        )}
        {(kind === 'm3u' || kind === 'file') && (
          <label className={`${LABEL} min-w-[16rem]`}>
            Guia XMLTV (opcional)
            <input value={guide} maxLength={2000} type="url" inputMode="url" autoComplete="off" spellCheck={false} onChange={event => setGuide(event.target.value)} placeholder="Se a lista não trouxer um" className={FIELD} />
          </label>
        )}
        {kind === 'xtream' && (
          <>
            <label className={`${LABEL} min-w-[16rem]`}>
              Servidor
              <input value={server} maxLength={500} type="url" inputMode="url" autoComplete="off" spellCheck={false} onChange={event => setServer(event.target.value)} placeholder="http://servidor:porta" className={FIELD} />
            </label>
            <label className={LABEL}>
              Usuário
              <input value={username} maxLength={200} autoComplete="off" spellCheck={false} onChange={event => setUsername(event.target.value)} className={FIELD} />
            </label>
            <label className={LABEL}>
              Senha
              <input value={password} maxLength={200} type="password" autoComplete="new-password" onChange={event => setPassword(event.target.value)} className={FIELD} />
            </label>
          </>
        )}
        {kind === 'stalker' && (
          <>
            <label className={`${LABEL} min-w-[16rem]`}>
              Endereço do portal
              <input value={portal} maxLength={500} type="url" inputMode="url" autoComplete="off" spellCheck={false} onChange={event => setPortal(event.target.value)} placeholder="http://portal:porta/c/" className={FIELD} />
            </label>
            <label className={LABEL}>
              MAC do aparelho
              <input value={mac} maxLength={32} autoComplete="off" autoCapitalize="characters" spellCheck={false} onChange={event => setMac(event.target.value)} placeholder="00:1A:79:00:00:00" className={FIELD} />
            </label>
          </>
        )}
        <button type="submit" disabled={disabled || busy || !filled} className="min-h-11 rounded-lg bg-violet-500 px-4 text-sm font-bold text-white transition hover:bg-violet-400 disabled:opacity-50">
          {busy ? (kind === 'file' ? 'Enviando…' : 'Baixando…') : 'Adicionar'}
        </button>
      </div>
    </form>
  )
}
