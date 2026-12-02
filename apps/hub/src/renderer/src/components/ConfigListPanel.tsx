import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { applyConfigItem, getConfigItems } from '@/api/client'
import type { ConfigItem, ConfigItemAction, ConfigItemKind, ConfigItemsResponse } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'
import {
  KIND_SPECS, filterItems, formatDate, itemDate, itemLabel, sortItems, validateFields,
} from '@/lib/configItems'
import type { KindSpec, SortKey, StateSpec } from '@/lib/configItems'

const PAGE = 50

const TONE: Record<StateSpec['tone'], string> = {
  good: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-200',
  warn: 'border-amber-400/25 bg-amber-400/10 text-amber-200',
  bad: 'border-red-400/25 bg-red-400/10 text-red-200',
  muted: 'border-white/10 bg-white/[0.04] text-ink-400',
}

const inputClass = 'w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-ink-100 outline-none placeholder:text-ink-600 focus:border-violet-400/50'
const primaryButton = 'min-h-11 rounded-lg border border-violet-400/30 bg-violet-400/15 px-4 text-sm font-bold text-violet-100 transition hover:bg-violet-400/25 disabled:cursor-not-allowed disabled:border-white/10 disabled:bg-white/[0.03] disabled:text-ink-500'

function StateBadge({ spec, state }: { spec: KindSpec; state: string }) {
  const info = spec.states[state]
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-bold ${TONE[info?.tone ?? 'muted']}`}>
      {info?.label ?? state}
    </span>
  )
}

function rateTone(rate: number): string {
  return rate >= 70 ? 'text-emerald-300' : rate >= 40 ? 'text-amber-300' : 'text-red-300'
}

function fieldsOf(spec: KindSpec, item: ConfigItem | null): Record<string, string> {
  return Object.fromEntries(spec.fields.map(f => [f.key, String(item?.[f.key as keyof ConfigItem] ?? '')]))
}

interface EditorProps {
  kind: ConfigItemKind
  spec: KindSpec
  /** `null` cria um item novo. */
  item: ConfigItem | null
  busy: boolean
  error: string | null
  onClose: () => void
  onSubmit: (actions: ConfigItemAction[]) => void
  onDelete: (item: ConfigItem) => void
}

function ItemEditor({ kind, spec, item, busy, error, onClose, onSubmit, onDelete }: EditorProps) {
  const titleId = useId()
  const [fields, setFields] = useState(() => fieldsOf(spec, item))
  const [state, setState] = useState(item?.state ?? spec.defaultState)
  const [reason, setReason] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [touched, setTouched] = useState(false)
  const firstField = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null)

  useEffect(() => { firstField.current?.focus() }, [])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const errors = useMemo(() => validateFields(kind, fields), [kind, fields])
  const original = useMemo(() => fieldsOf(spec, item), [spec, item])
  const fieldsChanged = spec.fields.some(f => fields[f.key].trim() !== original[f.key].trim())
  const stateChanged = item != null && state !== item.state
  const dirty = item == null || fieldsChanged || stateChanged
  const invalid = Object.keys(errors).length > 0

  const submit = () => {
    setTouched(true)
    if (invalid || !dirty) return
    const trimmed = Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, v.trim()]))
    if (item == null) {
      onSubmit([{ action: 'add', fields: trimmed, state, reason }])
      return
    }
    const actions: ConfigItemAction[] = []
    if (fieldsChanged) actions.push({ action: 'update', id: item.id, fields: trimmed })
    // O id de uma fonte é o nome: depois de renomear, o estado vai no id novo.
    if (stateChanged) actions.push({ action: 'state', id: trimmed[spec.primary] || item.id, state, reason })
    onSubmit(actions)
  }

  // Portal para o body: o painel de Configurações tem backdrop-filter, que vira
  // bloco de contenção de `position: fixed` e prenderia o card dentro dele.
  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-sm" onMouseDown={event => { if (event.target === event.currentTarget) onClose() }}>
      <div role="dialog" aria-modal="true" aria-labelledby={titleId}
        className="flex h-full w-full max-w-xl flex-col border-l border-white/10 bg-[#0c0b1a] shadow-2xl">
        <header className="flex items-start justify-between gap-3 border-b border-white/10 px-5 py-4">
          <div className="min-w-0">
            <p className="text-[11px] font-bold uppercase tracking-wider text-violet-300">
              {item ? `Editar ${spec.singular}` : `Adicionar ${spec.singular}`}
            </p>
            <h3 id={titleId} className="mt-0.5 truncate font-mono text-base font-bold text-ink-100">
              {item ? itemLabel(kind, item) : spec.newTitle}
            </h3>
          </div>
          <button type="button" onClick={onClose} className="btn-ghost min-h-11 text-xs" aria-label="Fechar">Fechar</button>
        </header>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {spec.fields.map((f, index) => {
            const id = `${titleId}-${f.key}`
            const showError = (touched || fields[f.key] !== original[f.key]) && errors[f.key]
            const common = {
              id,
              value: fields[f.key],
              placeholder: f.placeholder,
              'aria-invalid': Boolean(showError),
              'aria-describedby': `${id}-help`,
              className: `${inputClass} ${f.mono ? 'font-mono text-[13px]' : ''} ${showError ? 'border-red-400/60' : ''}`,
              onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
                setFields(prev => ({ ...prev, [f.key]: event.target.value })),
            }
            return (
              <div key={f.key}>
                <label htmlFor={id} className="mb-1.5 block text-xs font-bold text-ink-200">
                  {f.label}{f.required && <span className="text-violet-300"> *</span>}
                </label>
                {f.multiline
                  ? <textarea {...common} rows={3} ref={index === 0 ? (node => { firstField.current = node }) : undefined} />
                  : <input {...common} type="text" spellCheck={false} autoComplete="off" ref={index === 0 ? (node => { firstField.current = node }) : undefined} />}
                <p id={`${id}-help`} className={`mt-1 text-xs ${showError ? 'text-red-300' : 'text-ink-500'}`}>
                  {showError || f.help}
                </p>
              </div>
            )
          })}

          <fieldset>
            <legend className="mb-2 text-xs font-bold text-ink-200">Estado</legend>
            <div className="grid gap-2">
              {Object.entries(spec.states).map(([key, info]) => (
                <label key={key} className={`flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 transition ${
                  state === key ? 'border-violet-400/40 bg-violet-400/[0.08]' : 'border-white/10 hover:border-white/20'
                }`}>
                  <input type="radio" name={`${titleId}-state`} value={key} checked={state === key}
                    onChange={() => setState(key)} className="mt-1 accent-violet-500" />
                  <span>
                    <span className="block text-sm font-semibold text-ink-100">{info.label}</span>
                    <span className="block text-xs text-ink-500">{info.help}</span>
                  </span>
                </label>
              ))}
            </div>
            {(stateChanged || (item == null && state !== spec.defaultState)) && kind !== 'filters' && (
              <div className="mt-3">
                <label htmlFor={`${titleId}-reason`} className="mb-1.5 block text-xs font-bold text-ink-200">Motivo da mudança</label>
                <input id={`${titleId}-reason`} value={reason} onChange={event => setReason(event.target.value)}
                  placeholder="Opcional: fica registrado na linha e no histórico" className={inputClass} />
              </div>
            )}
          </fieldset>

          {item && (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 rounded-lg border border-white/10 bg-white/[0.025] p-3 text-xs">
              {item.stats?.success_rate != null && (
                <div><dt className="text-ink-500">Sucesso no último run</dt>
                  <dd className={`font-bold ${rateTone(item.stats.success_rate)}`}>{item.stats.success_rate.toLocaleString('pt-BR', { maximumFractionDigits: 1 })}%</dd></div>
              )}
              {item.stats?.valid != null && (
                <div><dt className="text-ink-500">Canais válidos</dt><dd className="font-bold text-ink-100">{item.stats.valid.toLocaleString('pt-BR')}</dd></div>
              )}
              {item.stats?.fetch_status && (
                <div><dt className="text-ink-500">Download</dt><dd className="font-bold text-ink-100">{item.stats.fetch_status}{item.stats.lines != null ? ` · ${item.stats.lines.toLocaleString('pt-BR')} linhas` : ''}</dd></div>
              )}
              {item.streams && <div><dt className="text-ink-500">Streams afetados</dt><dd className="font-bold text-ink-100">{Number(item.streams).toLocaleString('pt-BR')}</dd></div>}
              {item.expires && <div><dt className="text-ink-500">Expira em</dt><dd className="font-bold text-ink-100">{formatDate(item.expires)}</dd></div>}
              {item.reason && <div className="col-span-2"><dt className="text-ink-500">Motivo registrado</dt><dd className="text-ink-200">{item.reason}</dd></div>}
              <div><dt className="text-ink-500">Origem do estado</dt><dd className="text-ink-200">{item.auto ? 'Automação do pipeline' : 'Manual'}</dd></div>
              <div><dt className="text-ink-500">Última mudança</dt><dd className="text-ink-200">{formatDate(itemDate(item)) || 'sem registro'}</dd></div>
            </dl>
          )}

          {error && <p role="alert" className="rounded-lg border border-red-400/20 bg-red-400/[0.06] px-3 py-2 text-sm text-red-300">{error}</p>}
        </div>

        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 px-5 py-3">
          {item ? (
            confirmDelete ? (
              <span className="flex items-center gap-2 text-xs text-red-200">
                Apagar de vez?
                <button type="button" onClick={() => onDelete(item)} disabled={busy}
                  className="min-h-11 rounded-lg border border-red-400/40 bg-red-400/15 px-3 text-xs font-bold text-red-100 hover:bg-red-400/25">Sim, apagar</button>
                <button type="button" onClick={() => setConfirmDelete(false)} className="btn-ghost min-h-11 text-xs">Não</button>
              </span>
            ) : (
              <button type="button" onClick={() => setConfirmDelete(true)} disabled={busy}
                className="min-h-11 rounded-lg px-3 text-xs font-bold text-red-300 hover:bg-red-400/10">Apagar</button>
            )
          ) : <span />}
          <span className="flex gap-2">
            <button type="button" onClick={onClose} className="btn-ghost min-h-11 text-xs">Cancelar</button>
            <button type="button" onClick={submit} disabled={busy || !dirty || (touched && invalid)} className={primaryButton}>
              {busy ? 'Salvando…' : item ? 'Salvar' : 'Adicionar'}
            </button>
          </span>
        </footer>
      </div>
    </div>,
    document.body,
  )
}

/** Ação rápida da linha: o estado para onde o botão leva. */
function quickAction(kind: ConfigItemKind, item: ConfigItem): { state: string; label: string } {
  if (kind === 'blocked_hosts') {
    return item.state === 'blocked' ? { state: 'ignored', label: 'Liberar' } : { state: 'blocked', label: 'Bloquear' }
  }
  if (item.state === 'active') return { state: 'disabled', label: 'Desligar' }
  return { state: 'active', label: 'Reativar' }
}

export default function ConfigListPanel({ kind, backendReady }: { kind: ConfigItemKind; backendReady: boolean }) {
  const spec = KIND_SPECS[kind]
  const [data, setData] = useState<ConfigItemsResponse | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [stateFilter, setStateFilter] = useState('')
  const [sort, setSort] = useState<SortKey>('file')
  const [limit, setLimit] = useState(PAGE)
  const [editing, setEditing] = useState<ConfigItem | 'new' | null>(null)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; undo?: ConfigItem } | null>(null)

  const load = useCallback(async () => {
    if (!backendReady) return
    try {
      const res = await getConfigItems(kind)
      if (!res.ok) throw new Error(res.error ?? 'Falha ao ler a lista')
      setData(res)
      setLoadError(null)
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e))
    }
  }, [backendReady, kind])

  useEffect(() => deferEffect(load), [load])

  const run = useCallback(async (actions: ConfigItemAction[], done: string, undo?: ConfigItem) => {
    setBusy(true)
    setActionError(null)
    try {
      for (const action of actions) {
        const res = await applyConfigItem(kind, action)
        if (!res.ok) throw new Error(res.error ?? 'Falha ao salvar')
      }
      setEditing(null)
      setNotice({ text: done, undo })
      await load()
      return true
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e))
      // Uma ação pode ter passado antes da falha: a lista mostra o estado real.
      await load()
      return false
    } finally {
      setBusy(false)
    }
  }, [kind, load])

  const visible = useMemo(() => {
    const filtered = filterItems(data?.items ?? [], query, stateFilter)
    return sortItems(kind, filtered, sort)
  }, [data, query, stateFilter, sort, kind])

  if (!data) {
    return loadError
      ? (
        <div className="space-y-3">
          <p role="alert" className="text-sm text-red-300">{loadError}</p>
          <button type="button" onClick={() => void load()} className="btn-ghost min-h-11 text-xs">Tentar de novo</button>
        </div>
      )
      : <div className="skeleton h-72 w-full rounded-xl" aria-label={`Carregando ${spec.title.toLowerCase()}`} />
  }

  const page = visible.slice(0, limit)
  const hasRate = kind === 'sources'

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="max-w-2xl">
          <p className="text-sm text-ink-300">{spec.intro}</p>
          <p className="mt-1 text-xs text-ink-500">{spec.applies}</p>
        </div>
        <button type="button" onClick={() => { setActionError(null); setEditing('new') }} className={primaryButton}>
          Adicionar {spec.singular}
        </button>
      </div>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Filtrar por estado">
        <button type="button" onClick={() => { setStateFilter(''); setLimit(PAGE) }} aria-pressed={stateFilter === ''}
          className={`min-h-11 rounded-full border px-3 text-xs font-bold transition ${stateFilter === '' ? 'border-violet-400/40 bg-violet-400/15 text-violet-100' : 'border-white/10 text-ink-400 hover:text-ink-100'}`}>
          Todos <span className="ml-1 font-mono text-ink-500">{data.total.toLocaleString('pt-BR')}</span>
        </button>
        {data.states.map(key => (
          <button key={key} type="button" onClick={() => { setStateFilter(key); setLimit(PAGE) }} aria-pressed={stateFilter === key}
            className={`min-h-11 rounded-full border px-3 text-xs font-bold transition ${stateFilter === key ? 'border-violet-400/40 bg-violet-400/15 text-violet-100' : 'border-white/10 text-ink-400 hover:text-ink-100'}`}>
            {spec.states[key]?.label ?? key} <span className="ml-1 font-mono text-ink-500">{(data.counts[key] ?? 0).toLocaleString('pt-BR')}</span>
          </button>
        ))}
      </div>

      <div className="flex flex-col gap-2 sm:flex-row">
        <input type="search" value={query} onChange={event => { setQuery(event.target.value); setLimit(PAGE) }}
          placeholder={`Buscar em ${spec.title.toLowerCase()}`} aria-label={`Buscar em ${spec.title.toLowerCase()}`} className={`${inputClass} min-h-11`} />
        <select value={sort} onChange={event => setSort(event.target.value as SortKey)} aria-label="Ordenar"
          className={`${inputClass} min-h-11 sm:w-56`}>
          <option value="file">Ordem do arquivo</option>
          <option value="name">Nome (A–Z)</option>
          {hasRate && <option value="rate">Maior taxa de sucesso</option>}
          <option value="date">Mudança mais recente</option>
        </select>
      </div>

      {notice && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.06] px-3 py-2 text-sm text-emerald-200">
          <span>{notice.text}</span>
          {notice.undo && (
            <button type="button" className="btn-ghost min-h-11 text-xs" disabled={busy}
              onClick={() => {
                const undo = notice.undo!
                void run([{ action: 'add', fields: fieldsOf(spec, undo), state: undo.state, reason: undo.state === 'quarantine' ? undo.reason : undo.note ?? '' }], 'Item restaurado no fim da lista.')
              }}>
              Desfazer
            </button>
          )}
        </div>
      )}
      {actionError && editing == null && (
        <p role="alert" className="rounded-lg border border-red-400/20 bg-red-400/[0.06] px-3 py-2 text-sm text-red-300">{actionError}</p>
      )}

      <p className="text-xs text-ink-500" aria-live="polite">
        {visible.length.toLocaleString('pt-BR')} de {data.total.toLocaleString('pt-BR')} · <span className="font-mono">config/{data.file}</span>
        {data.modified_at && ` · arquivo alterado em ${formatDate(data.modified_at)}`}
      </p>

      {page.length === 0 ? (
        <div className="rounded-xl border border-dashed border-white/10 px-4 py-10 text-center text-sm text-ink-500">
          Nenhum item para este filtro.
        </div>
      ) : (
        <ul className="divide-y divide-white/5 overflow-hidden rounded-xl border border-white/10 bg-white/[0.02]">
          {page.map(item => {
            const quick = quickAction(kind, item)
            const rate = item.stats?.success_rate
            const date = formatDate(itemDate(item))
            const secondary = kind === 'sources' ? [item.group, item.notes].filter(Boolean).join(' · ') : kind === 'blocked_hosts' ? item.note : ''
            return (
              <li key={`${item.id}:${item.line}`} className="flex items-stretch">
                <button type="button" onClick={() => { setActionError(null); setEditing(item) }}
                  className="grid min-w-0 flex-1 gap-1 px-3 py-3 text-left transition hover:bg-white/[0.04] focus-visible:bg-white/[0.06] sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-4"
                  aria-label={`Editar ${itemLabel(kind, item)}`}>
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className={`truncate font-mono text-sm font-semibold ${item.state === spec.defaultState ? 'text-ink-100' : 'text-ink-400'}`}>{itemLabel(kind, item)}</span>
                      <StateBadge spec={spec} state={item.state} />
                      {item.auto && <span className="rounded border border-white/10 px-1.5 py-0.5 text-[10px] font-bold uppercase text-ink-500">auto</span>}
                    </span>
                    {secondary && <span className="mt-0.5 block truncate text-xs text-ink-500">{secondary}</span>}
                    {item.state !== spec.defaultState && item.reason && kind === 'sources' && (
                      <span className="mt-0.5 block truncate text-xs text-amber-200/80">{item.reason}</span>
                    )}
                  </span>
                  <span className="flex items-center gap-4 text-xs text-ink-500 sm:justify-end">
                    {hasRate && (
                      <span className={`w-14 text-right font-bold tabular-nums ${rate != null ? rateTone(rate) : ''}`} title="Taxa de sucesso no último run">
                        {rate != null ? `${rate.toLocaleString('pt-BR', { maximumFractionDigits: 1 })}%` : '—'}
                      </span>
                    )}
                    {item.expires && <span title="Bloqueio automático expira nesta data">expira {formatDate(item.expires)}</span>}
                    <span className="w-20 text-right tabular-nums" title="Última mudança">{date || '—'}</span>
                  </span>
                </button>
                <button type="button" disabled={busy}
                  onClick={() => void run([{ action: 'state', id: item.id, state: quick.state }], `${itemLabel(kind, item)}: ${spec.states[quick.state]?.label.toLowerCase() ?? quick.state}.`)}
                  className="min-h-11 flex-shrink-0 border-l border-white/5 px-3 text-xs font-bold text-violet-200 transition hover:bg-violet-400/10 disabled:opacity-50"
                  aria-label={`${quick.label} ${itemLabel(kind, item)}`}>
                  {quick.label}
                </button>
              </li>
            )
          })}
        </ul>
      )}

      {visible.length > page.length && (
        <div className="text-center">
          <button type="button" onClick={() => setLimit(value => value + PAGE)} className="btn-ghost min-h-11 text-xs">
            Mostrar mais {Math.min(PAGE, visible.length - page.length)}
          </button>
        </div>
      )}

      {editing != null && (
        <ItemEditor
          key={editing === 'new' ? 'new' : `${editing.id}:${editing.line}`}
          kind={kind}
          spec={spec}
          item={editing === 'new' ? null : editing}
          busy={busy}
          error={actionError}
          onClose={() => { setEditing(null); setActionError(null) }}
          onSubmit={actions => void run(actions, editing === 'new' ? 'Item adicionado.' : 'Alterações salvas.')}
          onDelete={item => void run([{ action: 'delete', id: item.id }], `${itemLabel(kind, item)} apagado.`, item)}
        />
      )}
    </div>
  )
}
