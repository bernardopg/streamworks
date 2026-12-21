import NavigationEditor from './NavigationEditor'
import { useState, useMemo, useRef, useCallback } from 'react'
import { useAppContext } from '@/context/AppContext'
import type { Category } from '@/types'
import type { CustomSidebarCategory } from '@/hooks/useSidebarPreferences'
import { Check, ChevronDown, ChevronUp, Eye, EyeOff, Layers3, Pencil, Plus, X } from 'lucide-react'

const DISPLAY_NAME_KEY = 'iptv_display_name'

function StatTile({ value, label }: { value: string | number; label: string }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-4 text-center">
      <div className="text-3xl font-black tabular-nums text-ink-50">{value}</div>
      <div className="mt-1 text-[11px] font-bold uppercase tracking-wider text-ink-500">{label}</div>
    </div>
  )
}

interface Props {
  sidebarCategories?: Category[]
  sourceCategories?: Category[]
  hiddenSidebarCategories?: string[]
  customSidebarCategories?: CustomSidebarCategory[]
  onSidebarVisibilityChange?: (slug: string, visible: boolean) => void
  onMoveSidebarCategory?: (slug: string, direction: -1 | 1) => void
  onAddSidebarCategory?: (title: string, sourceSlugs: string[]) => boolean
  onRemoveSidebarCategory?: (id: string) => void
  onRenameSidebarCategory?: (slug: string, title: string) => boolean
}

export default function ProfilePanel({
  sidebarCategories = [], sourceCategories = [], hiddenSidebarCategories = [],
  customSidebarCategories = [], onSidebarVisibilityChange, onMoveSidebarCategory,
  onAddSidebarCategory, onRemoveSidebarCategory, onRenameSidebarCategory,
}: Props): React.JSX.Element {
  const { favorites, favoriteEntries, importFavorites: importFavoriteItems, history, clearHistory, mpvAvailable, removeHistory } = useAppContext()
  const [name, setName] = useState(() => localStorage.getItem(DISPLAY_NAME_KEY) ?? '')
  const [editing, setEditing] = useState(false)
  const [importMsg, setImportMsg] = useState<string | null>(null)
  const [customTitle, setCustomTitle] = useState('')
  const [customSources, setCustomSources] = useState<string[]>([])
  const [editingCategory, setEditingCategory] = useState<string | null>(null)
  const [editingCategoryTitle, setEditingCategoryTitle] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)

  // Gosto computado: top grupos a partir do histórico de reprodução.
  const topGroups = useMemo(() => {
    const counts = new Map<string, number>()
    for (const ch of history) {
      const g = ch.group || 'Sem grupo'
      counts.set(g, (counts.get(g) ?? 0) + 1)
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6)
  }, [history])

  const saveName = useCallback(() => {
    localStorage.setItem(DISPLAY_NAME_KEY, name.trim())
    setEditing(false)
  }, [name])

  const exportFavorites = useCallback(() => {
    const blob = new Blob([JSON.stringify(favoriteEntries, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'iptv-favoritos.json'
    a.click()
    URL.revokeObjectURL(url)
  }, [favoriteEntries])

  const importFavorites = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      try {
        const parsed = JSON.parse(String(reader.result)) as unknown
        if (!Array.isArray(parsed)) throw new Error('formato inválido')
        // Aceita a exportação atual (chave do grupo) e a antiga (lista de canais).
        const imported = importFavoriteItems(parsed)
        setImportMsg(`${imported} favoritos importados.`)
      } catch (err) {
        setImportMsg(`Falha ao importar: ${err instanceof Error ? err.message : String(err)}`)
      }
    }
    reader.readAsText(file)
    e.target.value = ''
  }, [importFavoriteItems])

  const initial = (name.trim() || 'V')[0].toUpperCase()

  const createCustomCategory = () => {
    if (onAddSidebarCategory?.(customTitle, customSources)) {
      setCustomTitle('')
      setCustomSources([])
    }
  }

  const startCategoryRename = (category: Category) => {
    setEditingCategory(category.slug)
    setEditingCategoryTitle(category.title)
  }

  const saveCategoryRename = () => {
    if (editingCategory && onRenameSidebarCategory?.(editingCategory, editingCategoryTitle)) {
      setEditingCategory(null)
      setEditingCategoryTitle('')
    }
  }

  return (
    <section className="mx-[var(--page-pad)] my-5 space-y-5 desktop:my-7 desktop:space-y-6">
      <header className="flex items-center gap-4">
        <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500 to-violet-700 text-2xl font-black text-white shadow-glow">
          {initial}
        </div>
        <div className="flex-1">
          {editing ? (
            <div className="flex items-center gap-2">
              <input
                value={name}
                onChange={e => setName(e.target.value)}
                autoFocus
                onKeyDown={e => { if (e.key === 'Enter') saveName() }}
                placeholder="Seu nome"
                className="min-w-0 rounded-lg border border-white/10 bg-black/40 px-3 py-1.5 text-lg font-bold text-ink-50 outline-none focus:border-violet-400/40"
              />
              <button onClick={saveName} className="btn-ghost text-xs text-violet-200">Salvar</button>
            </div>
          ) : (
            <button onClick={() => setEditing(true)} className="group flex items-center gap-2 text-left touch:min-h-11">
              <h1 className="text-2xl font-black tracking-tight text-ink-50">{name.trim() || 'Você'}</h1>
              <span className="touch-visible-actions text-xs text-ink-500 opacity-100 transition sm:opacity-0 sm:group-hover:opacity-100">editar</span>
            </button>
          )}
          <p className="text-sm text-ink-500">
            Perfil local · {mpvAvailable ? 'mpv disponível' : 'mpv ausente'}
          </p>
        </div>
      </header>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <StatTile value={favorites.length} label="Favoritos" />
        <StatTile value={history.length} label="No histórico" />
        <StatTile value={topGroups.length} label="Grupos vistos" />
      </div>

      <NavigationEditor categories={sidebarCategories} />
      {sidebarCategories.length > 0 && (
        <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-5 shadow-card backdrop-blur-2xl">
          <div className="mb-4 flex items-start gap-3">
            <div className="rounded-xl border border-violet-400/20 bg-violet-400/10 p-2 text-violet-200">
              <Layers3 size={18} aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-ink-100">Categorias do menu lateral</h2>
              <p className="mt-1 text-xs leading-relaxed text-ink-500">Escolha quais categorias aparecem e ajuste a ordem.</p>
            </div>
          </div>

          <div className="space-y-1" aria-label="Organizar categorias do menu lateral">
            {sidebarCategories.map((category, index) => {
              const hidden = hiddenSidebarCategories.includes(category.slug)
              const custom = customSidebarCategories.find(item => `custom-${item.id}` === category.slug)
              return (
                <div key={category.slug} className="flex min-h-11 flex-wrap items-center gap-x-2 gap-y-1 rounded-xl py-0.5 border border-white/[0.06] bg-black/20 px-2.5">
                  {editingCategory === category.slug ? (
                    <input
                      value={editingCategoryTitle}
                      onChange={event => setEditingCategoryTitle(event.target.value)}
                      onKeyDown={event => {
                        if (event.key === 'Enter') saveCategoryRename()
                        if (event.key === 'Escape') setEditingCategory(null)
                      }}
                      autoFocus
                      aria-label={`Novo nome de ${category.title}`}
                      className="min-w-[7rem] flex-1 rounded-lg border border-violet-400/30 bg-black/40 px-2.5 py-1.5 text-sm text-ink-100 outline-none"
                    />
                  ) : (
                    <span className={`min-w-[7rem] flex-1 truncate text-sm font-medium ${hidden ? 'text-ink-500 line-through' : 'text-ink-200'}`}>{category.title}</span>
                  )}
                  {/* No celular estreito os botões descem para a linha de baixo,
                      em vez de espremer o nome até virar reticências. */}
                  <div className="ml-auto flex items-center gap-2">
                    <button disabled={index === 0} onClick={() => onMoveSidebarCategory?.(category.slug, -1)} className="flex h-8 w-8 items-center justify-center rounded-lg touch:h-11 touch:w-11 text-ink-500 transition hover:bg-white/5 hover:text-ink-200 disabled:opacity-20" aria-label={`Mover ${category.title} para cima`}><ChevronUp size={15} /></button>
                    <button disabled={index === sidebarCategories.length - 1} onClick={() => onMoveSidebarCategory?.(category.slug, 1)} className="flex h-8 w-8 items-center justify-center rounded-lg touch:h-11 touch:w-11 text-ink-500 transition hover:bg-white/5 hover:text-ink-200 disabled:opacity-20" aria-label={`Mover ${category.title} para baixo`}><ChevronDown size={15} /></button>
                    <button
                      onClick={() => onSidebarVisibilityChange?.(category.slug, hidden)}
                      className={`flex h-8 w-8 items-center justify-center rounded-lg touch:h-11 touch:w-11 transition ${hidden ? 'text-ink-500 hover:bg-white/5 hover:text-ink-300' : 'text-violet-300 hover:bg-violet-400/10'}`}
                      aria-label={hidden ? `Mostrar ${category.title}` : `Ocultar ${category.title}`}
                      title={hidden ? 'Mostrar no menu' : 'Ocultar do menu'}
                    >
                      {hidden ? <EyeOff size={16} /> : <Eye size={16} />}
                    </button>
                    {editingCategory === category.slug ? (
                      <>
                        <button onClick={saveCategoryRename} disabled={!editingCategoryTitle.trim()} className="flex h-8 w-8 items-center justify-center rounded-lg touch:h-11 touch:w-11 text-emerald-300 transition hover:bg-emerald-400/10 disabled:opacity-30" aria-label={`Salvar nome de ${category.title}`}><Check size={15} /></button>
                        <button onClick={() => setEditingCategory(null)} className="flex h-8 w-8 items-center justify-center rounded-lg touch:h-11 touch:w-11 text-ink-500 transition hover:bg-white/5 hover:text-ink-200" aria-label="Cancelar renomeação"><X size={15} /></button>
                      </>
                    ) : (
                      <button onClick={() => startCategoryRename(category)} className="flex h-8 w-8 items-center justify-center rounded-lg touch:h-11 touch:w-11 text-ink-500 transition hover:bg-white/5 hover:text-violet-200" aria-label={`Renomear ${category.title}`} title="Renomear"><Pencil size={14} /></button>
                    )}
                    {custom && (
                      <button onClick={() => onRemoveSidebarCategory?.(custom.id)} className="flex h-8 w-8 items-center justify-center rounded-lg touch:h-11 touch:w-11 text-ink-500 transition hover:bg-red-500/10 hover:text-red-300" aria-label={`Excluir categoria ${category.title}`} title="Excluir"><X size={15} /></button>
                    )}
                  </div>
                </div>
              )
            })}
          </div>

          <div className="mt-5 border-t border-white/10 pt-4">
            <h3 className="text-xs font-bold text-ink-300">Criar categoria personalizada</h3>
            <p className="mt-1 text-[11px] text-ink-500">Combine seções existentes em um único atalho.</p>
            <div className="mt-3 flex flex-col gap-2 sm:flex-row">
              <input
                value={customTitle}
                onChange={event => setCustomTitle(event.target.value)}
                onKeyDown={event => { if (event.key === 'Enter') createCustomCategory() }}
                placeholder="Ex.: Minha programação"
                aria-label="Nome da categoria personalizada"
                className="min-w-0 flex-1 rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-ink-100 outline-none placeholder:text-ink-500 focus:border-violet-400/40"
              />
              <button onClick={createCustomCategory} disabled={!customTitle.trim() || customSources.length === 0} className="btn-ghost inline-flex items-center justify-center gap-2 text-xs disabled:opacity-40">
                <Plus size={14} /> Criar
              </button>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {sourceCategories.filter(category => category.slug !== 'todos').map(category => {
                const selected = customSources.includes(category.slug)
                return (
                  <button
                    key={category.slug}
                    onClick={() => setCustomSources(previous => selected ? previous.filter(slug => slug !== category.slug) : [...previous, category.slug])}
                    aria-pressed={selected}
                    className={`rounded-full border px-3 py-1 text-[11px] font-semibold transition touch:min-h-11 ${selected ? 'border-violet-400/30 bg-violet-400/15 text-violet-100' : 'border-white/10 bg-white/[0.025] text-ink-500 hover:text-ink-300'}`}
                  >
                    {category.title}
                  </button>
                )
              })}
            </div>
          </div>
        </div>
      )}

      {topGroups.length > 0 && (
        <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-5 shadow-card backdrop-blur-2xl">
          <h2 className="mb-3 text-[11px] font-bold uppercase tracking-wider text-ink-400">Seu gosto · grupos mais assistidos</h2>
          <div className="flex flex-wrap gap-2">
            {topGroups.map(([group, count]) => (
              <span key={group} className="inline-flex items-center gap-1.5 rounded-full border border-violet-400/20 bg-violet-400/10 px-3 py-1 text-sm text-violet-100">
                {group}
                <span className="rounded-full bg-violet-400/20 px-1.5 text-[10px] tabular-nums text-violet-200">{count}</span>
              </span>
            ))}
          </div>
        </div>
      )}

      {history.length > 0 && (
        <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-5 shadow-card backdrop-blur-2xl">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-[11px] font-bold uppercase tracking-wider text-ink-400">Assistidos recentemente</h2>
            <button onClick={clearHistory} className="btn-ghost text-xs text-red-300">Limpar histórico</button>
          </div>
          <div className="max-h-72 space-y-1 overflow-y-auto pr-1">
            {history.slice(0, 20).map(ch => (
              <div key={ch.id} className="flex items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-white/[0.03]">
                <span className="flex-1 truncate text-sm text-ink-200">{ch.title}</span>
                <span className="text-[11px] text-ink-500">{ch.group}</span>
                <button onClick={() => removeHistory(ch.id)} className="-m-2 flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg text-ink-500 hover:text-red-300 touch:h-11 touch:w-11" aria-label={`Remover ${ch.title} do histórico`}><X size={14} aria-hidden="true" /></button>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-2xl border border-white/10 bg-[#0A0A14]/88 p-5 shadow-card backdrop-blur-2xl">
        <h2 className="mb-3 text-[11px] font-bold uppercase tracking-wider text-ink-400">Backup de favoritos</h2>
        <div className="flex flex-wrap items-center gap-3">
          <button onClick={exportFavorites} disabled={favorites.length === 0} className="btn-ghost text-xs disabled:opacity-40">
            Exportar JSON
          </button>
          <button onClick={() => fileRef.current?.click()} className="btn-ghost text-xs">Importar JSON</button>
          <input ref={fileRef} type="file" accept="application/json" onChange={importFavorites} className="hidden" />
          {importMsg && <span className="text-[11px] text-ink-500">{importMsg}</span>}
        </div>
      </div>
    </section>
  )
}
