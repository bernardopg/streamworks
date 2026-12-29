import { useEffect, useMemo, useState } from 'react'
import { ListVideo, Play, SkipForward } from 'lucide-react'
import { fetchWatchlist, listImage } from '@/api/client'
import type { TrackingTitle } from '@/api/client'
import { useAppContext } from '@/context/AppContext'
import { openAddonTitle } from '@/lib/cinemaIntent'
import { nextEpisodes, waitingSeries } from '@/lib/nextEpisodes'
import type { NextEpisode } from '@/lib/nextEpisodes'
import { activeServices } from '@/lib/tracking'
import type { VodPlayback } from '@/lib/vod'

// ADD-11: as fileiras do Cinema que saem do que a pessoa já viu.

function Row({ label, icon, children }: { label: string; icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="mx-auto max-w-[1600px] px-[var(--page-pad)] pt-6" aria-label={label}>
      <h2 className="mb-3 flex items-center gap-2 text-base font-black text-white sm:text-lg">
        <span className="flex h-8 w-8 items-center justify-center rounded-xl border border-amber-200/15 bg-amber-100/[0.06] text-amber-200">{icon}</span>
        {label}
      </h2>
      <div className="-m-1.5 flex snap-x gap-3 overflow-x-auto p-1.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">{children}</div>
    </section>
  )
}

function Card({ title, detail, action, logo, onClick }: { title: string; detail: string; action: string; logo?: string; onClick: () => void }) {
  const [failed, setFailed] = useState(false)
  return (
    <button type="button" onClick={onClick} aria-label={action} className="flex min-h-20 w-[min(17rem,78vw)] flex-shrink-0 snap-start items-center gap-3 rounded-2xl border border-white/[0.08] bg-[#101018] p-2.5 text-left transition hover:border-amber-300/40 focus:outline-none focus-visible:border-amber-300/60">
      <span className="flex h-16 w-11 flex-shrink-0 items-center justify-center overflow-hidden rounded-lg bg-white/[0.06] text-amber-200">
        {logo && !failed
          ? <img src={listImage(logo)} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)} className="h-full w-full object-cover" />
          : <Play size={16} aria-hidden="true" />}
      </span>
      <span className="min-w-0 flex-1">
        <span className="line-clamp-2 text-sm font-black leading-tight text-white">{title}</span>
        <span className="mt-1 line-clamp-2 block text-xs text-amber-200/90">{detail}</span>
      </span>
    </button>
  )
}

/** O episódio seguinte das séries cujo último episódio foi visto até o fim. */
export function NextEpisodesRow({ onPlay }: { onPlay: (...playback: VodPlayback) => void }) {
  const { titleProgress } = useAppContext()
  const points = useMemo(() => waitingSeries(titleProgress ?? {}), [titleProgress])
  // O progresso muda a cada poucos segundos; a consulta só se repete quando a
  // lista de episódios vistos muda.
  const signature = points.map(point => `${point.id}:${point.season}:${point.episode}:${point.seen.size}`).join('|')
  const [found, setFound] = useState<{ signature: string; items: NextEpisode[] }>({ signature: '', items: [] })
  useEffect(() => {
    if (!signature) return undefined
    let current = true
    void nextEpisodes(points).then(items => { if (current) setFound({ signature, items }) })
    return () => { current = false }
  }, [signature]) // eslint-disable-line react-hooks/exhaustive-deps

  // Resposta de uma lista que já mudou mostraria um episódio que acabou de ser visto.
  if (found.signature !== signature || found.items.length === 0) return null
  return (
    <Row label="Próximos episódios" icon={<SkipForward size={16} aria-hidden="true" />}>
      {found.items.map(item => (
        <Card key={item.key} title={item.series} detail={item.label} logo={item.logo} action={`Assistir ${item.series}, ${item.label}`} onClick={() => onPlay(...item.playback)} />
      ))}
    </Row>
  )
}

/** A lista "para assistir" das contas conectadas; abre a ficha pelos addons. */
export function WatchlistRow() {
  const [items, setItems] = useState<TrackingTitle[]>([])
  useEffect(() => {
    let current = true
    void activeServices()
      .then(services => Promise.all(services.map(service => fetchWatchlist(service.id).then(res => res.items ?? []).catch(() => []))))
      .then(lists => {
        if (!current) return
        // O mesmo título marcado nos dois serviços aparece uma vez. Sem id do
        // IMDb não há como abri-lo.
        setItems([...new Map(lists.flat().filter(item => item.imdb).map(item => [item.imdb, item])).values()])
      })
    return () => { current = false }
  }, [])
  if (items.length === 0) return null
  return (
    <Row label="Para assistir" icon={<ListVideo size={16} aria-hidden="true" />}>
      {items.map(item => (
        <Card
          key={item.imdb}
          title={item.title}
          detail={[item.kind === 'movie' ? 'Filme' : 'Série', item.year].filter(Boolean).join(' · ')}
          action={`Abrir ${item.title}`}
          onClick={() => openAddonTitle({
            id: item.imdb, type: item.kind, name: item.title, poster: '', poster_shape: 'poster', background: '',
            release_info: item.year ? String(item.year) : '', genres: [], description: '', imdb_rating: '', runtime: '',
          })}
        />
      ))}
    </Row>
  )
}
