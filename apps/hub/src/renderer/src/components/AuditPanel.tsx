import { useEffect, useState } from 'react'
import { KIND_SPECS } from '@/lib/configItems'
import { getAudit, type AuditChange, type AuditKind } from '@/api/client'

const kinds = { sources: 'Fontes', vod_sources: 'Fontes do Cinema', filters: 'Filtros', blocked_hosts: 'Hosts bloqueados', logo_aliases: 'Aliases de logo', epgs: 'EPGs', discovery_seeds: 'Seeds de descoberta', 'runtime-settings': 'Ajustes', secrets: 'Segredos' }
const actions: Record<string, string> = { state: 'Mudança de estado', add: 'Inclusão', update: 'Edição', delete: 'Exclusão', set: 'Definição', revoke: 'Revogação' }
const field = 'min-h-11 min-w-0 rounded-lg border border-white/10 bg-black/40 px-3 text-sm text-ink-200'

function describeValue(value: unknown, kind: AuditKind): string {
  if (value == null) return '—'
  if (kind === 'secrets') {
    if (typeof value === 'object' && 'value' in value) {
      if (value.value === 'definido') return 'Definido'
      if (value.value === 'ausente') return 'Ausente'
    }
    const defined = typeof value === 'object' && 'defined' in value ? value.defined : value
    return typeof defined === 'boolean' ? (defined ? 'Definido' : 'Ausente') : '••••'
  }
  if (typeof value !== 'object') return String(value)
  // Uma URL de fonte pode conter credenciais até no caminho.
  if (kind === 'runtime-settings' && 'value' in value) return value.value === '' ? 'Padrão' : String(value.value)
  return Object.entries(value).filter(([key, v]) => v != null && v !== '' && !['line', 'stats', 'updated_at', 'updated_by'].includes(key))
    .map(([key, v]) => {
      if (key === 'state' && kind !== 'runtime-settings') return KIND_SPECS[kind].states[String(v)]?.label ?? String(v)
      return `${key}: ${/url|token|password|secret/i.test(key) ? '••••' : String(v)}`
    }).join(' · ')
}

function Changes({ kind }: { kind: AuditKind }) {
  const [changes, setChanges] = useState<AuditChange[] | null>(null)
  const [error, setError] = useState(false)
  const [query, setQuery] = useState('')
  useEffect(() => {
    let active = true
    getAudit(kind).then(res => { if (active) setChanges(res.changes) })
      .catch(() => { if (active) setError(true) })
    return () => { active = false }
  }, [kind])
  if (error) return <p role="alert" className="text-red-300">Não foi possível ler o histórico.</p>
  if (!changes) return <div className="skeleton h-32" aria-label="Carregando histórico" />
  const rows = changes.map(change => ({
    ...change, action: actions[change.action] ?? change.action, before: describeValue(change.before, kind), after: describeValue(change.after, kind),
  })).filter(({ actor, at, id, key, before, after, action }) =>
    [actor, at, id, key, before, after, action].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  return <>
    <input type="search" aria-label="Filtrar histórico" className={`${field} w-full`} placeholder="Buscar por pessoa, chave, data ou valor"
      value={query} onChange={e => setQuery(e.target.value)} />
    {!rows.length && <p>Nenhuma alteração encontrada.</p>}
    {rows.map(({ at, actor, action, id, key, before, after }, index) => (
      <article key={index} className="space-y-2 rounded-xl border border-white/10 bg-white/[0.025] p-3">
        <div className="flex flex-wrap justify-between gap-2">
          <strong className="font-mono text-violet-200">{id ?? key} · {action}</strong>
          <span>{actor} · <time dateTime={at}>{new Date(at).toLocaleString('pt-BR')}</time></span>
        </div>
        <dl className="grid gap-3 sm:grid-cols-2">
          <div><dt className="text-ink-500">Antes</dt><dd>{before}</dd></div>
          <div><dt className="text-ink-500">Depois</dt><dd>{after}</dd></div>
        </dl>
      </article>
    ))}
  </>
}

export default function AuditPanel({ backendReady }: { backendReady: boolean }) {
  const [kind, setKind] = useState<AuditKind>('sources')
  return <div className="space-y-3 text-xs text-ink-300 [overflow-wrap:anywhere]">
    <label className="flex flex-wrap items-center gap-3">Últimas 100 alterações
      <select aria-label="Tipo de alteração" value={kind} onChange={e => setKind(e.target.value as AuditKind)} className={field}>
        {Object.entries(kinds).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select>
    </label>
    {backendReady && <Changes key={kind} kind={kind} />}
  </div>
}
