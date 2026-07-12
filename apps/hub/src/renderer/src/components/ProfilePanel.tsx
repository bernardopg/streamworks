import { useState, useMemo, useRef, useCallback } from 'react'
import { useAppContext } from '@/context/AppContext'
import type { Channel } from '@/types'

const DISPLAY_NAME_KEY = 'iptv_display_name'
const FAVORITES_KEY = 'iptv_favorites_v1'

function StatTile({ value, label }: { value: string | number; label: string }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-4 text-center">
      <div className="text-3xl font-black tabular-nums text-ink-50">{value}</div>
      <div className="mt-1 text-[11px] font-bold uppercase tracking-wider text-ink-500">{label}</div>
    </div>
  )
}

export default function ProfilePanel(): React.JSX.Element {
  const { favorites, history, clearHistory, mpvAvailable, removeHistory } = useAppContext()
  const [name, setName] = useState(() => localStorage.getItem(DISPLAY_NAME_KEY) ?? '')
  const [editing, setEditing] = useState(false)
  const [importMsg, setImportMsg] = useState<string | null>(null)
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
    const blob = new Blob([JSON.stringify(favorites, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'iptv-favoritos.json'
    a.click()
    URL.revokeObjectURL(url)
  }, [favorites])

  const importFavorites = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      try {
        const parsed = JSON.parse(String(reader.result)) as Channel[]
        if (!Array.isArray(parsed)) throw new Error('formato inválido')
        // Mescla com favoritos existentes (dedup por id) e persiste no mesmo key do hook.
        const existing = JSON.parse(localStorage.getItem(FAVORITES_KEY) ?? '[]') as Channel[]
        const byId = new Map(existing.map(c => [c.id, c]))
        for (const c of parsed) if (c?.id) byId.set(c.id, c)
        localStorage.setItem(FAVORITES_KEY, JSON.stringify([...byId.values()]))
        setImportMsg(`${parsed.length} favoritos importados. Recarregue para aplicar.`)
      } catch (err) {
        setImportMsg(`Falha ao importar: ${err instanceof Error ? err.message : String(err)}`)
      }
    }
    reader.readAsText(file)
    e.target.value = ''
  }, [])

  const initial = (name.trim() || 'V')[0].toUpperCase()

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
            <button onClick={() => setEditing(true)} className="group flex items-center gap-2 text-left">
              <h1 className="text-2xl font-black tracking-tight text-ink-50">{name.trim() || 'Você'}</h1>
              <span className="touch-visible-actions text-xs text-ink-600 opacity-100 transition sm:opacity-0 sm:group-hover:opacity-100">editar</span>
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
                <span className="text-[11px] text-ink-600">{ch.group}</span>
                <button onClick={() => removeHistory(ch.id)} className="text-ink-700 hover:text-red-300" aria-label={`Remover ${ch.title} do histórico`}>✕</button>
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
