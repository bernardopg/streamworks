import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { applyConfigItem, getConfigItems } from '@/api/client'
import type { ConfigItem, ConfigItemAction, ConfigItemKind, ConfigItemsResponse } from '@/api/client'
import { deferEffect } from '@/lib/deferEffect'
import {
  KIND_SPECS, MASK, MASK_HELP, SOURCE_TYPES, filterItems, formatDate, itemDate, itemLabel, maskErrors, sortItems, validateFields,
} from '@/lib/configItems'
import type { KindSpec, SortKey, StateSpec } from '@/lib/configItems'
import { useBackToClose } from '@/hooks/useBackToClose'

const PAGE = 50

const TONE: Record<StateSpec['tone'], string> = {
  good: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-200',
  warn: 'border-amber-400/25 bg-amber-400/10 text-amber-200',
  bad: 'border-red-400/25 bg-red-400/10 text-red-200',
  muted: 'border-white/10 bg-white/[0.04] text-ink-400',
}

const inputClass = 'min-h-11 min-w-0 w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm text-ink-100 outline-none placeholder:text-ink-600 focus:border-violet-400/50'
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
  const firstField = useRef<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement | null>(null)

  useBackToClose(true, onClose)
  useEffect(() => { firstField.current?.focus() }, [])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const original = useMemo(() => fieldsOf(spec, item), [spec, item])
  const errors = useMemo(() => ({
    ...validateFields(kind, fields.mirror === item?.mirror ? { ...fields, mirror: '' } : fields),
    ...(kind === 'filters' ? {} : maskErrors(fields, original)),
  }) as Record<string, string>, [kind, fields, item, original])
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
              onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
                setFields(prev => ({ ...prev, [f.key]: event.target.value })),
            }
            return (
              <div key={f.key}>
                <label htmlFor={id} className="mb-1.5 block text-xs font-bold text-ink-200">
                  {f.label}{f.required && <span className="text-violet-300"> *</span>}
                </label>
                {f.multiline
                  ? <textarea {...common} rows={3} ref={index === 0 ? (node => { firstField.current = node }) : undefined} />
                  : f.choices ? <select {...common}>
                    <option value="">{f.placeholder}</option>
                    {fields[f.key] && !f.choices.includes(fields[f.key]) && <option value={fields[f.key]}>{fields[f.key]} (legado)</option>}
                    {f.choices.map(choice => <option key={choice}>{choice}</option>)}
                  </select>
                  : <input {...common} type="text" spellCheck={false} autoComplete="off" ref={index === 0 ? (node => { firstField.current = node }) : undefined} />}
                <p id={`${id}-help`} className={`mt-1 text-xs ${showError ? 'text-red-300' : 'text-ink-500'}`}>
                  {showError || (kind !== 'filters' && fields[f.key].includes('://') && fields[f.key].includes(MASK) ? MASK_HELP : f.help)}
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
            {(stateChanged || (item == null && state !== spec.defaultState)) && kind !== 'filters' && kind !== 'logo_aliases' && (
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

function typeHelp({ type = 'unknown', linear = 0, vod = 0, measured_at = '' }: ConfigItem): string {
  return `${SOURCE_TYPES[type].help} ${linear.toLocaleString('pt-BR')} canais e ${vod.toLocaleString('pt-BR')} títulos em ${formatDate(measured_at)}.`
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
  const [typeFilter, setTypeFilter] = useState('')
  const [sort, setSort] = useState<SortKey>('file')
  const [limit, setLimit] = useState(PAGE)
  const [editing, setEditing] = useState<ConfigItem | 'new' | null>(null)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [notice, setNotice] = useState<{ text: string; undo?: ConfigItemAction[] } | null>(null)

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

  async function batch(actions: ConfigItemAction[], originals?: ConfigItem[]) {
    // Sem `originals` é o Desfazer: apagar o item recém-incluído não pede confirmação.
    if (originals && actions[0]?.action === 'delete' && !window.confirm(`Apagar a seleção (${actions.length})? Os itens restaurados voltarão ao fim da lista.`)) return
    setBusy(true)
    setActionError(null)
    setNotice(null)
    const passed: string[] = []
    const failed: string[] = []
    const undo: ConfigItemAction[] = []
    let restored = false
    let revision = data?.revision
    // Cada POST regrava o mesmo arquivo. Não disputar o próximo com o anterior.
    for (const [index, action] of actions.entries()) {
      const item = originals?.[index]
      const label = item ? itemLabel(kind, item) : action.id ?? action.fields?.[spec.primary] ?? 'Item'
      try {
        const res = await applyConfigItem(kind, revision ? { ...action, revision } : action)
        if (res.ok) revision = res.revision
        if (!res.ok) throw new Error(res.error ?? 'Falha ao salvar')
        passed.push(label)
        restored ||= res.action === 'add'
        if (item) undo.push(action.action === 'delete' ? { action: 'restore', id: item.id, op: res.op } : {
          action: 'state', id: item.id, state: item.state,
          ...(item.state === 'quarantine' && { reason: item.reason }),
        })
      } catch (e) {
        failed.push(`${label}: ${e instanceof Error ? e.message : String(e)}`)
      }
    }
    setSelected([])
    if (passed.length) {
      const text = !originals && actions.length === 1 && restored
        ? 'Item restaurado no fim da lista.'
        : `${originals ? 'Concluído' : 'Restaurado'} (${passed.length}): ${passed.join(', ')}`
      setNotice({ text, undo })
    }
    if (failed.length) setActionError(`Falha (${failed.length}): ${failed.join(' · ')}`)
    await load()
    setBusy(false)
  }

  const run = useCallback(async (actions: ConfigItemAction[], done: string) => {
    let undo: ConfigItemAction[] | undefined
    setBusy(true)
    setActionError(null)
    try {
      let revision = data?.revision
      let id: string | undefined
      let op: string | undefined
      for (const action of actions) {
        const request = id ? { ...action, id } : action
        const res = await applyConfigItem(kind, revision ? { ...request, revision } : request)
        revision = res.revision
        id = res.id ?? request.id
        if (!res.ok) throw new Error(res.error ?? 'Falha ao salvar')
        if (action.action === 'update' || action.action === 'delete') op = res.op
      }
      if (actions[0].action === 'delete') undo = [{ action: 'restore', id: actions[0].id, op }]
      else if (id) {
        const original = data?.items.find(item => item.id === actions[0].id)
        if (actions[0].action === 'add') undo = [{ action: 'delete', id }]
        else if (original) {
          undo = []
          if (actions.some(a => a.action === 'state')) undo.push({ action: 'state', id, state: original.state, reason: original.reason })
          if (actions.some(a => a.action === 'update')) undo.push({ action: 'restore', id, op })
        }
      }
      setSelected([])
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
  }, [data, kind, load])

  const visible = useMemo(() => {
    const filtered = filterItems(data?.items ?? [], query, stateFilter, typeFilter)
    return sortItems(kind, filtered, sort)
  }, [data, query, stateFilter, typeFilter, sort, kind])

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
  const picked = page.filter(item => selected.includes(item.id))
  const hasRate = kind === 'sources' || kind === 'vod_sources'
  // Servidor antigo não mede o tipo: sem o campo, nada de coluna vazia.
  const hasType = data.items.some(item => item.type)

  return (
    <div className="space-y-4 [overflow-wrap:anywhere]">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="max-w-2xl">
          <p className="text-sm text-ink-300">{spec.intro}</p>
          <p className="mt-1 text-xs text-ink-500">{spec.applies}</p>
        </div>
        <button type="button" disabled={busy} onClick={() => { setActionError(null); setEditing('new') }} className={primaryButton}>
          Adicionar {spec.singular}
        </button>
      </div>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Filtrar por estado">
        <button type="button" onClick={() => { setStateFilter(''); setLimit(PAGE); setSelected([]) }} aria-pressed={stateFilter === ''}
          className={`min-h-11 rounded-full border px-3 text-xs font-bold transition ${stateFilter === '' ? 'border-violet-400/40 bg-violet-400/15 text-violet-100' : 'border-white/10 text-ink-400 hover:text-ink-100'}`}>
          Todos <span className="ml-1 font-mono text-ink-500">{data.total.toLocaleString('pt-BR')}</span>
        </button>
        {data.states.map(key => (
          <button key={key} type="button" onClick={() => { setStateFilter(key); setLimit(PAGE); setSelected([]) }} aria-pressed={stateFilter === key}
            className={`min-h-11 rounded-full border px-3 text-xs font-bold transition ${stateFilter === key ? 'border-violet-400/40 bg-violet-400/15 text-violet-100' : 'border-white/10 text-ink-400 hover:text-ink-100'}`}>
            {spec.states[key]?.label ?? key} <span className="ml-1 font-mono text-ink-500">{(data.counts[key] ?? 0).toLocaleString('pt-BR')}</span>
          </button>
        ))}
      </div>

      <div className="flex flex-col gap-2 sm:flex-row">
        <input type="search" value={query} onChange={event => { setQuery(event.target.value); setLimit(PAGE); setSelected([]) }}
          placeholder={`Buscar em ${spec.title.toLowerCase()}`} aria-label={`Buscar em ${spec.title.toLowerCase()}`} className={`${inputClass} min-h-11`} />
        {hasType && <select value={typeFilter} aria-label="Filtrar por tipo" className={`${inputClass} min-h-11 sm:w-48 sm:shrink-0`}
          onChange={event => { setTypeFilter(event.target.value); setLimit(PAGE); setSelected([]) }}>
          <option value="">Todos os tipos</option>
          {Object.entries(SOURCE_TYPES).map(([type, { label }]) => <option key={type} value={type}>{label}</option>)}
        </select>}
        <select value={sort} onChange={event => setSort(event.target.value as SortKey)} aria-label="Ordenar"
          className={`${inputClass} min-h-11 sm:w-56 sm:shrink-0`}>
          <option value="file">Ordem do arquivo</option>
          <option value="name">Nome (A–Z)</option>
          {hasRate && <option value="rate">Maior taxa de sucesso</option>}
          <option value="date">Mudança mais recente</option>
        </select>
      </div>

      {page.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-300">
          <label className="flex min-h-11 items-center gap-2 px-2">
            <input type="checkbox" disabled={busy} aria-label="Selecionar página" checked={picked.length === page.length}
              onChange={e => setSelected(e.target.checked ? page.map(item => item.id) : [])} />
            Selecionar página ({picked.length}/{page.length})
          </label>
          {picked.length > 0 && <>
            {Object.entries({ quarantine: 'Pôr em quarentena', active: 'Reativar seleção', blocked: 'Bloquear seleção', ignored: 'Liberar seleção', disabled: 'Desligar seleção' })
              .filter(([state]) => data.states.includes(state))
              .map(([state, label]) => {
                const targets = picked.filter(item => item.state !== state)
                return <button key={state} className="btn-ghost min-h-11 text-xs" disabled={busy || !targets.length}
                  onClick={() => void batch(targets.map(({ id }) => ({ action: 'state', id, state })), targets)}>{label}</button>
              })}
            <button className="btn-ghost min-h-11 text-xs text-red-300" disabled={busy}
              onClick={() => void batch(picked.map(({ id }) => ({ action: 'delete', id })), picked)}>Apagar seleção</button>
          </>}
        </div>
      )}
      {loadError && <p role="alert" className="text-sm text-red-300">{loadError}</p>}
      {notice && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.06] px-3 py-2 text-sm text-emerald-200">
          <span>{notice.text}</span>
          {!!notice.undo?.length && (
            <button type="button" className="btn-ghost min-h-11 text-xs" disabled={busy}
              onClick={() => void batch(notice.undo!)}>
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
            const secondary = [item.country, item.country && item.url, item.group, item.mode, item.notes, item.note].filter(Boolean).join(' · ')
            return (
              <li key={`${item.id}:${item.line}`} className="flex items-stretch">
                <label className="flex min-w-11 items-center justify-center">
                  <input type="checkbox" disabled={busy} aria-label={`Selecionar ${itemLabel(kind, item)}`} checked={selected.includes(item.id)}
                    onChange={e => setSelected(e.target.checked ? [...selected, item.id] : selected.filter(id => id !== item.id))} />
                </label>
                <button type="button" disabled={busy} onClick={() => { setActionError(null); setEditing(item) }}
                  className="grid min-w-0 flex-1 gap-1 px-3 py-3 text-left transition hover:bg-white/[0.04] focus-visible:bg-white/[0.06] sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-4"
                  aria-label={`Editar ${itemLabel(kind, item)}`}>
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className={`truncate font-mono text-sm font-semibold ${item.state === spec.defaultState ? 'text-ink-100' : 'text-ink-400'}`}>{itemLabel(kind, item)}</span>
                      <StateBadge spec={spec} state={item.state} />
                      {item.type && item.type !== 'unknown' && (
                        <span className="rounded border border-white/10 px-1.5 py-0.5 text-[10px] font-bold text-ink-300" title={typeHelp(item)}>
                          {SOURCE_TYPES[item.type].label}
                        </span>
                      )}
                      {item.auto && <span className="rounded border border-white/10 px-1.5 py-0.5 text-[10px] font-bold uppercase text-ink-500">auto</span>}
                    </span>
                    {secondary && <span className="mt-0.5 block truncate text-xs text-ink-500">{secondary}</span>}
                    {item.state !== spec.defaultState && item.reason && spec.states.quarantine && (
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
          onDelete={item => void run([{ action: 'delete', id: item.id }], `${itemLabel(kind, item)} apagado.`)}
        />
      )}
    </div>
  )
}
