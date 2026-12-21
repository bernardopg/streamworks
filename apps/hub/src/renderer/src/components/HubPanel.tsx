import { useAppContext } from '@/context/AppContext'
import { useMemo, useState } from 'react'
import { Clapperboard, Clock3, Heart, Radio, Trash2 } from 'lucide-react'
import type { Channel, ChannelGroup, ChannelVariant } from '@/types'
import { channelToGroup } from '@/lib/groups'
import ChannelCard from './ChannelCard'
import { useArrowNav } from '@/hooks/useArrowNav'

export const VERSION = '1.25.1'

/** Favoritos à mostra antes de "Mostrar todos": três fileiras no celular. */
export const HOME_FAVORITES_PREVIEW = 12

interface Props {
  categories?: import('@/types').Category[]
  onNavigate: (slug: string) => void
  onPlay?: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  onClearHistory?: () => void
  favorites?: ChannelGroup[]
  history?: Channel[]
}

const noop = () => {}

/**
 * Início: os canais da pessoa e mais nada. Favoritos numa grade fixa, porque
 * são o atalho do dia a dia, e os assistidos recentemente numa fileira.
 * "Continuar assistindo" é de filme e série e fica no Cinema; status do
 * backend e plataformas saíram daqui (Operações e Configurações os mostram).
 */
export default function HubPanel({
  onNavigate, categories = [],
  onPlay = noop,
  onClearHistory,
  favorites = [],
  history = [],
}: Props) {
  const [showAll, setShowAll] = useState(false)
  const onGridNav = useArrowNav('grid')
  const onRowNav = useArrowNav('row')
  const { continueWatching, workspace } = useAppContext()
  const recommendations = useMemo(() => {
    const counts = new Map<string, number>()
    // O slug continua válido quando o usuário renomeia a categoria.
    for (const item of history) {
      for (const category of categories) {
        if (['todos', 'destaque'].includes(category.slug)) continue
        if (item.categories?.includes(category.slug) || category.title.toLowerCase() === item.group?.toLowerCase()) {
          counts.set(category.slug, (counts.get(category.slug) ?? 0) + 1)
        }
      }
    }
    return categories.filter(c => counts.has(c.slug))
      .sort((a, b) => counts.get(b.slug)! - counts.get(a.slug)!).slice(0, 4)
  }, [history, categories])
  const empty = favorites.length === 0 && history.length === 0 && !continueWatching.length && !workspace?.saved?.length
  // Grupos estáveis entre renders: o ChannelCard é memoizado.
  const historyGroups = useMemo(() => history.map(channelToGroup), [history])
  const shownFavorites = showAll ? favorites : favorites.slice(0, HOME_FAVORITES_PREVIEW)
  const hiddenFavorites = favorites.length - shownFavorites.length

  return (
    <section
      className="mx-auto w-full max-w-[1600px] space-y-8 px-[var(--page-pad)] py-5 sm:space-y-10 sm:py-8"
      aria-label="Início"
    >
      <h1 className="sr-only">Início</h1>

      <div className="flex flex-wrap gap-2">
        {continueWatching.length > 0 && <button className="btn-violet min-h-11" onClick={() => onNavigate('__resume__')}>Continuar assistindo · {continueWatching.length}</button>}
        {!!workspace?.saved?.length && <button className="btn-ghost min-h-11" onClick={() => onNavigate('__list__')}>Minha lista · {workspace.saved.length}</button>}
        {recommendations.map(c => <button key={c.slug} className="btn-ghost min-h-11" onClick={() => onNavigate(c.slug)}>Mais de {c.title}</button>)}
      </div>
      {empty && (
        <div className="mx-auto max-w-lg rounded-3xl border border-white/10 bg-white/[0.03] px-6 py-10 text-center">
          <span className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border border-violet-300/20 bg-violet-400/10 text-violet-200">
            <Heart size={26} aria-hidden="true" />
          </span>
          <h2 className="text-lg font-black text-white">Seus canais aparecem aqui</h2>
          <p className="mx-auto mt-2 max-w-sm text-sm leading-relaxed text-ink-400">
            Toque no coração de um canal para fixá-lo nesta tela. O que você assistir também fica guardado, em qualquer aparelho ligado a este backend.
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-2">
            <button type="button" onClick={() => onNavigate('destaque')} className="btn-violet inline-flex min-h-11 items-center gap-2 text-sm">
              <Radio size={16} aria-hidden="true" /> Ver canais ao vivo
            </button>
            <button type="button" onClick={() => onNavigate('__cinema__')} className="btn-ghost inline-flex min-h-11 items-center gap-2 text-sm">
              <Clapperboard size={16} aria-hidden="true" /> Abrir o Cinema
            </button>
          </div>
        </div>
      )}

      {!empty && (
        <section aria-labelledby="home-favorites">
          <SectionHeader id="home-favorites" icon={<Heart size={16} fill="currentColor" aria-hidden="true" />} tone="text-red-300" title="Favoritos" count={favorites.length} />
          {favorites.length === 0 ? (
            <p className="rounded-2xl border border-dashed border-white/10 px-4 py-5 text-sm leading-relaxed text-ink-400">
              Nenhum favorito ainda. Toque no coração de um canal, aqui embaixo ou no Ao vivo, para fixá-lo.
            </p>
          ) : (
            <>
              <div
                className="grid grid-cols-[repeat(auto-fill,minmax(var(--card-min),1fr))] gap-[var(--card-gap)]"
                onKeyDown={onGridNav}
                data-home-grid
              >
                {shownFavorites.map(group => (
                  <ChannelCard key={group.key} group={group} onPlay={onPlay} layout="grid" />
                ))}
              </div>
              {(hiddenFavorites > 0 || showAll) && favorites.length > HOME_FAVORITES_PREVIEW && (
                <button
                  type="button"
                  onClick={() => setShowAll(value => !value)}
                  aria-expanded={showAll}
                  className="mt-4 inline-flex min-h-11 items-center rounded-xl border border-white/10 px-4 text-sm font-bold text-violet-200 transition hover:border-violet-300/40 hover:bg-violet-400/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/50"
                >
                  {showAll ? 'Mostrar menos' : `Mostrar todos (${favorites.length})`}
                </button>
              )}
            </>
          )}
        </section>
      )}

      {history.length > 0 && (
        <section aria-labelledby="home-history">
          <SectionHeader
            id="home-history"
            icon={<Clock3 size={16} aria-hidden="true" />}
            tone="text-emerald-300"
            title="Assistidos recentemente"
            count={history.length}
            action={onClearHistory && (
              <button
                type="button"
                onClick={onClearHistory}
                className="inline-flex min-h-11 items-center gap-1.5 rounded-xl px-3 text-xs font-bold text-ink-400 transition hover:bg-red-500/10 hover:text-red-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-400/40"
              >
                <Trash2 size={14} aria-hidden="true" /> Limpar
              </button>
            )}
          />
          <div className="channels-scroll" onKeyDown={onRowNav} aria-label="Assistidos recentemente">
            {historyGroups.map(group => (
              <ChannelCard key={group.key} group={group} onPlay={onPlay} />
            ))}
          </div>
        </section>
      )}
    </section>
  )
}

function SectionHeader({ id, icon, tone, title, count, action }: {
  id: string
  icon: React.ReactNode
  tone: string
  title: string
  count: number
  action?: React.ReactNode
}) {
  return (
    <div className="mb-3 flex min-h-11 items-center justify-between gap-3">
      <h2 id={id} className="flex min-w-0 items-center gap-2 text-base font-black tracking-tight text-white sm:text-lg">
        <span className={`flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] ${tone}`}>
          {icon}
        </span>
        <span className="truncate">{title}</span>
        {count > 0 && <span className="font-mono text-xs font-normal text-ink-500">{count}</span>}
      </h2>
      {action}
    </div>
  )
}
