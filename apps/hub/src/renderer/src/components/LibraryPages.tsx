import { VERSION } from './HubPanel'
import { useState } from 'react'
import { Bookmark, Check, ChevronRight, X } from 'lucide-react'
import { useAppContext } from '@/context/AppContext'
import { identity, type Saved } from '@/lib/workspace'
import { openSeries, openAddonTitle } from '@/lib/cinemaIntent'
import { tmdbImage, vodPlayback } from '@/lib/vod'
import type { Channel, ChannelVariant } from '@/types'
import { fetchVodMovies } from '@/api/client'

function compactMeta(meta: import('@/types').VodMeta | null | undefined) {
  return meta && { ...meta, cast: [], directors: [], overview: '', backdrop_path: '' }
}

export function SaveButton({ entry }: { entry: Saved }) {
  const { workspace, customize } = useAppContext()
  const list = workspace?.saved ?? []
  const active = list.some(v => identity(v) === identity(entry))
  const full = !active && list.length >= 100
  function toggle() {
    // A lista guarda referências. Nunca replicar URL de reprodução ou cabeçalhos.
    const ref: Saved = entry.kind === 'addon'
      ? { kind: 'addon', item: { ...entry.item, description: '', background: '', genres: [] } }
      : entry.kind === 'movie'
        ? { kind: 'movie', item: { ...entry.item, url:'', headers:undefined, source:'', sources:undefined, meta: compactMeta(entry.item.meta) } }
        : { kind: 'series', item: { ...entry.item, meta: compactMeta(entry.item.meta) } }
    customize?.({ saved: active ? list.filter(v => identity(v) !== identity(entry)) : [ref,...list] })
  }
  return <button disabled={full} aria-pressed={active} onClick={toggle} className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-white/10 px-4 text-sm font-semibold aria-pressed:text-violet-200">
    {active ? <Check size={17}/> : <Bookmark size={17}/>}{full ? 'Lista cheia (100)' : active ? 'Na minha lista' : 'Minha lista'}
  </button>
}

interface Props {
  navigate: (slug: string) => void
  /**
   * Chamada no clique, antes de consultar o catálogo. A função devolvida toca o
   * título, a não ser que outro tenha sido aberto (ou o player fechado) enquanto isso.
   */
  begin: () => (channel: Channel, variants?: ChannelVariant[]) => void
}
export function SavedPage({ navigate, begin }: Props) {
  const { workspace, customize } = useAppContext()
  const list = workspace?.saved ?? []
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function open(entry: Saved) {
    if (entry.kind === 'movie') {
      setBusy(true)
      setError('')
      const play = begin()
      try {
        const res = await fetchVodMovies({ q: entry.item.title, limit: 100 })
        const item = res.items.find(v => v.id === entry.item.id || v.sources?.some(source => source.id === entry.item.id) || identity({kind:'movie',item:v}) === identity(entry))
        if (!item) setError('Filme indisponível no catálogo atual.')
        else play(...vodPlayback(item, 'movie'))
      } catch { setError('Não foi possível consultar o catálogo.') }
      finally { setBusy(false) }
      return
    }
    if (entry.kind === 'series') openSeries(entry.item)
    else openAddonTitle(entry.item)
    navigate('__cinema__')
  }
  return <section className="p-[var(--page-pad)]">
    <h1 className="mb-4 text-xl font-bold">Minha lista</h1>
    {!list.length && <button className="min-h-11 text-violet-300" onClick={() => navigate('__cinema__')}>Abra o Cinema para salvar um título</button>}
    {error && <p role="alert">{error}</p>}
    <div className="grid grid-cols-3 gap-3 md:grid-cols-5 desktop:grid-cols-7">{list.map(entry => {
      const title = entry.kind === 'addon' ? entry.item.name : entry.item.title
      const src = entry.kind === 'addon' ? entry.item.poster : tmdbImage(entry.item.meta?.poster_path,'w342') || entry.item.logo
      return <div key={identity(entry)} className="relative">
        <button className="w-full text-left" disabled={busy} onClick={() => void open(entry)}>
          {src?.startsWith('https://') && <img className="aspect-[2/3] w-full rounded-xl object-cover" referrerPolicy="no-referrer" alt="" src={src}/>}
          <span className={src?.startsWith('https://')?'sr-only':'flex aspect-[2/3] items-center rounded-xl bg-white/10 p-2 text-xs'}>{title}</span>
        </button>
        <button className="absolute right-0 top-0 grid size-11 place-items-center rounded-full bg-black/65" onClick={() => customize?.({saved:list.filter(v=>v!==entry)})} aria-label={`Remover ${title}`}><X size={16}/></button>
      </div>
    })}</div>
  </section>
}

export function Administration({ navigate }: Pick<Props,'navigate'>) {
  const links = [
    ['__stats__','Estatísticas','Qualidade, volume e resultados'],
    ['__settings__','Configurações','Rede, reprodução e fontes'],
    ['__addons__','Addons','Catálogos e integrações'],
    ['__debug__','Diagnóstico','Logs e erros do aplicativo'],
    ...(window.electron ? [['__operations__','Operações','Pipeline, agendamentos e Kodi']] : []),
  ]
  return <section className="mx-auto max-w-3xl p-[var(--page-pad)]">
    <header className="my-4 flex flex-wrap items-baseline justify-between gap-2">
      <h1 className="text-xl font-bold">Administração</h1>
      <span className="text-xs tabular-nums text-ink-400">StreamWorks {VERSION}</span>
    </header>
    {links.map(([id,label,desc])=><button key={id} className="flex w-full items-center justify-between border-b border-white/10 py-4 text-left hover:text-violet-200" onClick={()=>navigate(id)}>
      <span>{label}<small className="block text-ink-400">{desc}</small></span><ChevronRight size={18}/>
    </button>)}
  </section>
}
