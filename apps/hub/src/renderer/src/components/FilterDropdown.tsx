import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { ChevronDown, Check, X } from 'lucide-react'

export interface FilterOption {
  value: string
  label: string
  count?: number
  icon?: string
}

interface Props {
  label: string
  options: FilterOption[]
  /** Valor selecionado; `''` significa "todos". */
  value: string
  onChange: (value: string) => void
  allLabel?: string
  /** Busca dentro da lista; ligada por padrão quando há muitas opções. */
  searchable?: boolean
  /**
   * Contagem de "todos". Só quem chama sabe se ela existe: um canal tem várias
   * edições, qualidades e formatos, e a soma das opções contaria o mesmo canal
   * várias vezes (872 em "Todos" numa aba de 677). Sem ela, nada é exibido.
   */
  allCount?: number
}

// Dropdown genérico de filtro. A lista de países e de modalidades não cabia em
// uma fileira de chips: o que passava da largura sumia sem rolagem visível.
// Qualquer filtro novo da grade reaproveita este componente.
export default function FilterDropdown({
  label, options, value, onChange, allLabel = 'Todos', searchable, allCount,
}: Props) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const rootRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const listId = useId()
  const withSearch = searchable ?? options.length > 8
  const selected = options.find(option => option.value === value)

  const visible = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase('pt-BR')
    if (!needle) return options
    return options.filter(option => option.label.toLocaleLowerCase('pt-BR').includes(needle))
  }, [options, query])

  useEffect(() => {
    if (!open) return
    const onPointer = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onPointer)
    document.addEventListener('keydown', onKey)
    if (withSearch) searchRef.current?.focus()
    return () => {
      document.removeEventListener('mousedown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, withSearch])

  // A busca zera ao fechar; ajustado no render quando `open` muda, sem efeito.
  const [wasOpen, setWasOpen] = useState(open)
  if (wasOpen !== open) {
    setWasOpen(open)
    if (!open) setQuery('')
  }

  const choose = (next: string) => {
    onChange(next)
    setOpen(false)
  }

  return (
    <div ref={rootRef} className="relative shrink-0">
      <div
        className={`flex min-h-9 items-center rounded-xl border text-xs font-bold transition sm:min-h-10 ${
          value
            ? 'border-violet-400/40 bg-violet-500/20 text-violet-100'
            : 'border-white/10 bg-white/[0.025] text-ink-300 hover:border-white/20 hover:text-white'
        }`}
      >
        <button
          type="button"
          onClick={() => setOpen(previous => !previous)}
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-controls={listId}
          className="flex min-h-9 items-center gap-1.5 rounded-xl px-3 py-1.5 touch:min-h-11 focus:outline-none focus:ring-2 focus:ring-violet-500/40 sm:min-h-10 sm:gap-2 sm:py-2"
        >
          {/* No celular "Todos" some: "País ▾" já diz que não há filtro e os
              três filtros cabem numa linha de 375 pt. */}
          <span className={selected ? 'hidden text-ink-500 sm:inline' : 'text-ink-400 sm:text-ink-500'}>
            {label}<span className="hidden sm:inline">:</span>
          </span>
          <span className={`max-w-[9rem] truncate sm:max-w-[12rem] ${selected ? '' : 'hidden sm:inline'}`}>
            {selected ? `${selected.icon ? `${selected.icon} ` : ''}${selected.label}` : allLabel}
          </span>
          <ChevronDown size={14} aria-hidden="true" className={`transition-transform ${open ? 'rotate-180' : ''}`} />
        </button>
        {value && (
          <button
            type="button"
            onClick={() => choose('')}
            aria-label={`Limpar filtro ${label}`}
            className="mr-1 rounded-lg p-1.5 text-violet-300 touch:p-3 hover:bg-white/10 hover:text-white"
          >
            <X size={12} aria-hidden="true" />
          </button>
        )}
      </div>

      {open && (
        // Celular: folha inferior (a lista de 288 pt saía da tela no 3º filtro).
        <div className="pb-safe fixed inset-x-0 bottom-0 z-50 max-h-[70dvh] overflow-hidden rounded-t-2xl border border-white/10 bg-[#12121a] shadow-2xl animate-fade-in sm:absolute sm:inset-x-auto sm:bottom-auto sm:left-0 sm:top-full sm:z-30 sm:mt-2 sm:w-72 sm:rounded-xl sm:pb-0">
          {withSearch && (
            <div className="border-b border-white/8 p-2">
              <input
                ref={searchRef}
                value={query}
                onChange={event => setQuery(event.target.value)}
                placeholder={`Buscar ${label.toLocaleLowerCase('pt-BR')}`}
                aria-label={`Buscar ${label.toLocaleLowerCase('pt-BR')}`}
                className="min-h-9 w-full rounded-lg border border-white/10 bg-black/30 px-3 text-xs touch:min-h-11 text-white outline-none placeholder:text-ink-500 focus:border-violet-400/40"
              />
            </div>
          )}
          <ul id={listId} role="listbox" aria-label={label} className="max-h-80 overflow-y-auto py-1">
            <DropdownItem label={allLabel} count={allCount || undefined} active={!value} onClick={() => choose('')} />
            {visible.map(option => (
              <DropdownItem
                key={option.value}
                label={`${option.icon ? `${option.icon} ` : ''}${option.label}`}
                count={option.count}
                active={option.value === value}
                onClick={() => choose(option.value)}
              />
            ))}
            {visible.length === 0 && (
              <li className="px-3 py-2 text-xs text-ink-500">Nada encontrado</li>
            )}
          </ul>
        </div>
      )}
    </div>
  )
}

function DropdownItem({ label, count, active, onClick }: {
  label: string
  count?: number
  active: boolean
  onClick: () => void
}) {
  return (
    <li role="option" aria-selected={active}>
      <button
        type="button"
        onClick={onClick}
        className={`flex min-h-9 w-full items-center gap-2 px-3 py-1.5 text-left text-xs font-medium transition touch:min-h-11 touch:text-sm ${
          active ? 'bg-violet-500/20 text-violet-100' : 'text-ink-300 hover:bg-white/[0.05] hover:text-white'
        }`}
      >
        <span className="w-3.5 flex-shrink-0">{active && <Check size={13} aria-hidden="true" />}</span>
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {count != null && <span className="font-mono text-[10px] text-ink-500">{count}</span>}
      </button>
    </li>
  )
}
