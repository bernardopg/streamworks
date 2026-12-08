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

  const filled = name.trim() && (kind === 'm3u' ? url.trim() : server.trim() && username.trim() && password)

  const submit = async () => {
    if (!filled) return
    const input: AddonListInput = kind === 'm3u'
      ? { kind, name: name.trim(), url: url.trim() }
      : { kind, name: name.trim(), server: server.trim(), username: username.trim(), password }
    if (await onSubmit(input)) {
      setName('')
      setUrl('')
      setServer('')
      setUsername('')
      setPassword('')
    }
  }

  return (
    <form className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.02] p-3" aria-label="Adicionar lista ou conta" onSubmit={event => { event.preventDefault(); void submit() }}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-xs font-black uppercase tracking-wider text-ink-200">Sua lista ou conta</h3>
        <div role="radiogroup" aria-label="Tipo" className="ml-auto flex rounded-lg border border-white/10 p-0.5 text-xs">
          {([['m3u', 'Lista M3U'], ['xtream', 'Conta Xtream']] as const).map(([value, label]) => (
            <button key={value} type="button" role="radio" aria-checked={kind === value} onClick={() => setKind(value)} className={`rounded-md px-3 py-1.5 font-bold transition ${kind === value ? 'bg-violet-500 text-white' : 'text-ink-400 hover:text-ink-100'}`}>{label}</button>
          ))}
        </div>
      </div>
      <p className="text-xs leading-relaxed text-ink-500">
        Canais, filmes e séries da sua lista aparecem no Cinema, em Addons, e na busca.
        O servidor baixa a lista agora e a relê a cada 12 horas.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <label className={LABEL}>
          Nome
          <input value={name} maxLength={60} autoComplete="off" onChange={event => setName(event.target.value)} placeholder="Ex.: Minha lista" className={FIELD} />
        </label>
        {kind === 'm3u' ? (
          <label className={`${LABEL} min-w-[16rem]`}>
            URL da lista
            <input value={url} maxLength={2000} type="url" inputMode="url" autoComplete="off" spellCheck={false} onChange={event => setUrl(event.target.value)} placeholder="http://…/lista.m3u" className={FIELD} />
          </label>
        ) : (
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
        <button type="submit" disabled={disabled || busy || !filled} className="min-h-11 rounded-lg bg-violet-500 px-4 text-sm font-bold text-white transition hover:bg-violet-400 disabled:opacity-50">
          {busy ? 'Baixando…' : 'Adicionar'}
        </button>
      </div>
    </form>
  )
}
