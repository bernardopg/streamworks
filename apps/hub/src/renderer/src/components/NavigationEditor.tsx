import { useAppContext } from '@/context/AppContext'
import { defaults, groups, destinations, pages, type Destination } from '@/lib/workspace'
import { ArrowDown, ArrowUp, GripVertical, Pin } from 'lucide-react'
import type { Category } from '@/types'

export default function NavigationEditor({ categories }: { categories: Category[] }) {
  const { workspace: prefs, customize } = useAppContext()
  const sections = Object.values(groups)
  const order = sections.flatMap(group => (prefs?.order ?? destinations).filter(id => group.includes(id)))
  const sameGroup = (i: number, j: number) => sections.some(group => group.includes(order[i]) && group.includes(order[j]))
  const tabs = prefs?.tabs ?? defaults
  const hidden = prefs?.hidden ?? []
  const pins = prefs?.pins ?? []
  function move(from: number, to: number) {
    if (!sameGroup(from, to)) return
    const next = [...order]
    next.splice(to, 0, ...next.splice(from, 1))
    customize?.({ order: next })
  }
  return <details className="my-4 rounded-2xl border border-white/10 bg-white/[.025] p-4">
    <summary className="cursor-pointer py-3 font-bold">Personalizar navegação</summary>
    <label className="block py-2">Página inicial
      <select className="mt-1 block min-h-11 w-full rounded-lg bg-[#191925] px-3" value={prefs?.home ?? '__hub__'} onChange={e => customize?.({ home: e.target.value as Destination })}>
        {order.filter(id => id !== '__search__').map(id => <option key={id} value={id}>{pages[id]}</option>)}
      </select>
    </label>
    <h3 className="mt-3 font-semibold">Barra do celular</h3>
    <div className="my-2 grid grid-cols-2 gap-2">{tabs.map((id, i) => <select key={i} aria-label={`Atalho ${i+1}`} className="min-h-11 min-w-0 rounded-lg bg-[#191925] px-2" value={id}
      onChange={e => {
        const next = [...tabs]
        const value = e.target.value as Destination
        const old = tabs.indexOf(value)
        if (old >= 0) next[old] = id
        next[i] = value
        customize?.({ tabs: next })
      }}>
      {order.map(key => <option key={key} value={key}>{pages[key]}</option>)}
    </select>)}</div>
    <h3 className="mt-4 font-semibold">Menu lateral</h3>
    <p className="mb-2 text-sm text-ink-400">Arraste ou use as setas para ordenar dentro de cada grupo. Desmarque para ocultar no menu.</p>
    {order.map((id,i) => <div key={id} draggable onDragStart={e => e.dataTransfer.setData('text/plain', id)}
      onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); move(order.indexOf(e.dataTransfer.getData('text/plain') as Destination), i) }}
      className="flex items-center gap-2 border-b border-white/5 text-sm">
      <GripVertical size={16} className="cursor-grab text-ink-500" />
      <label className="flex min-h-11 flex-1 items-center gap-2"><input type="checkbox" checked={!hidden.includes(id)} onChange={() => customize?.({ hidden: hidden.includes(id) ? hidden.filter(k => k !== id) : [...hidden,id] })} />{pages[id]}</label>
      {[-1,1].map(dir => <button key={dir} className="grid size-11 place-items-center disabled:opacity-20" disabled={!sameGroup(i, i+dir)} aria-label={`${dir<0?'Subir':'Descer'} aba ${pages[id]}`} onClick={() => move(i,i+dir)}>{dir<0?<ArrowUp size={16}/>:<ArrowDown size={16}/>}</button>)}
    </div>)}
    <h3 className="mt-4 font-semibold">Fixar categorias</h3>
    <div className="flex flex-wrap gap-2 py-3">{categories.filter(c => !c.slug.startsWith('__') && !destinations.some(d => d === c.slug)).map(c => <button key={c.slug} aria-pressed={pins.includes(c.slug)} className="flex min-h-11 items-center gap-1 rounded-xl bg-white/5 px-3 text-sm aria-pressed:bg-violet-500/40" onClick={() => customize?.({ pins: pins.includes(c.slug) ? pins.filter(k => k !== c.slug) : [...pins,c.slug] })}><Pin size={14}/>{c.title}</button>)}</div>
    <button className="min-h-11 text-violet-300" onClick={() => customize?.({ categories:{ order:[], hidden:[], custom:[], renamed:{} }, home:'__hub__', order:destinations, pins:[], hidden:[], tabs:defaults })}>Restaurar navegação padrão</button>
  </details>
}
