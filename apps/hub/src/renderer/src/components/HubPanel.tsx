import {
  ArrowUpRight,
  CheckCircle2,
  Clapperboard,
  Globe2,
  MonitorPlay,
  Play,
  Radio,
  Search,
  Smartphone,
  TerminalSquare,
} from 'lucide-react'
import type { BackendStateResponse, Channel, ChannelGroup, ChannelVariant } from '@/types'
import type { VodProgress } from '@/lib/library'
import { channelToGroup } from '@/lib/groups'
import { formatPlaybackClock } from '@/lib/format'
import BrandMark from './BrandMark'
import CategoryRow from './CategoryRow'

export const VERSION = '1.14.0'
const ANDROID_GUIDE = 'https://gitlab.com/bernardopg/streamworks/-/blob/main/docs/platforms/android.md'

interface Props {
  backendReady: boolean
  backendState: BackendStateResponse | null
  onNavigate: (slug: string) => void
  onPlay?: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  onSearch?: () => void
  favorites?: ChannelGroup[]
  history?: Channel[]
  continueWatching?: VodProgress[]
}

interface PlatformLink {
  name: string
  environment: string
  icon: typeof MonitorPlay
  action: string
  run: () => void
}

function openExternal(url: string): void {
  if (window.electron) {
    void window.electron.shellOpen(url)
  } else {
    window.open(url, '_blank', 'noopener,noreferrer')
  }
}

function environmentLabel(): string {
  if (!window.electron) return 'Browser · PWA'
  const names: Record<string, string> = {
    linux: 'Linux · Wayland/X11',
    win32: 'Windows · Desktop',
    darwin: 'macOS · Desktop',
  }
  return names[window.electron.platform] ?? 'Desktop nativo'
}

const noop = () => {}

/**
 * Início do Hub: o que a pessoa estava vendo vem primeiro (continuar,
 * recentes, favoritos). As plataformas viraram uma faixa compacta no rodapé —
 * antes ocupavam a tela inteira como vitrine, dentro do próprio app.
 */
export default function HubPanel({
  backendReady,
  backendState,
  onNavigate,
  onPlay = noop,
  onSearch,
  favorites = [],
  history = [],
  continueWatching = [],
}: Props) {
  const platforms: PlatformLink[] = [
    {
      name: 'TV & Desktop',
      environment: environmentLabel(),
      icon: MonitorPlay,
      action: 'Abrir biblioteca',
      run: () => onNavigate('destaque'),
    },
    {
      name: 'Web & iOS',
      environment: 'Browser · PWA · LAN',
      icon: Globe2,
      action: window.electron ? 'Abrir no browser' : 'Usar nesta tela',
      run: () => window.electron
        ? openExternal('http://127.0.0.1:8472/app/')
        : onNavigate('destaque'),
    },
    {
      name: 'Android & TV',
      environment: 'Android · TV · Cast',
      icon: Smartphone,
      action: 'Guia de distribuição',
      run: () => openExternal(ANDROID_GUIDE),
    },
    {
      name: 'Operações & CLI',
      environment: 'Python · Local-first',
      icon: TerminalSquare,
      action: 'Abrir operações',
      run: () => onNavigate('__operations__'),
    },
  ]
  const empty = favorites.length === 0 && history.length === 0 && continueWatching.length === 0

  return (
    <section className="mx-auto w-full max-w-[1600px] space-y-6 px-[var(--page-pad)] py-5 sm:space-y-8 sm:py-8" aria-label="StreamWorks Hub">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3">
          <span className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-2xl border border-violet-300/20 bg-white/[0.04] sm:h-12 sm:w-12">
            <BrandMark className="h-7 w-7 sm:h-9 sm:w-9" />
          </span>
          <div className="min-w-0">
            <h1 className="text-lg font-black tracking-tight text-white sm:text-2xl">
              {empty ? 'Bem-vindo ao StreamWorks' : 'Continue de onde parou'}
            </h1>
            <p className="mt-0.5 flex items-center gap-1.5 text-xs text-ink-400">
              <CheckCircle2 size={13} className={backendReady ? 'text-emerald-400' : 'text-amber-400'} aria-hidden="true" />
              Backend {backendReady ? 'pronto' : 'iniciando'}
              <span className="text-ink-500">·</span>
              {backendState?.web_app ? 'PWA disponível' : 'PWA preparando'}
            </p>
          </div>
        </div>
        {/* No celular a barra de abas já leva a Ao vivo, Cinema e Buscar. */}
        <div className="hidden flex-wrap gap-2 md:flex">
          <button type="button" onClick={() => onNavigate('destaque')} className="btn-violet inline-flex min-h-11 items-center gap-2 text-sm">
            <Radio size={16} aria-hidden="true" /> Ao vivo
          </button>
          <button type="button" onClick={() => onNavigate('__cinema__')} className="btn-ghost inline-flex min-h-11 items-center gap-2 text-sm">
            <Clapperboard size={16} aria-hidden="true" /> Cinema
          </button>
          {onSearch && (
            <button type="button" onClick={onSearch} className="btn-ghost inline-flex min-h-11 items-center gap-2 text-sm">
              <Search size={16} aria-hidden="true" /> Buscar
            </button>
          )}
        </div>
      </header>

      {continueWatching.length > 0 && (
        <section aria-label="Continuar assistindo">
          <h2 className="mb-3 text-sm font-black text-white">Continuar assistindo</h2>
          <div className="flex gap-3 overflow-x-auto pb-2">
            {continueWatching.slice(0, 12).map(entry => (
              <ResumeCard key={entry.channel.id} entry={entry} onPlay={() => onPlay(entry.channel)} />
            ))}
          </div>
        </section>
      )}

      {history.length > 0 && (
        <CategoryRow
          category={{ slug: '__home_history__', title: 'Assistido recentemente', count: history.length }}
          groups={history.map(channelToGroup)}
          onPlay={onPlay}
          isActive={false}
        />
      )}

      {favorites.length > 0 && (
        <CategoryRow
          category={{ slug: '__home_favorites__', title: 'Meus favoritos', count: favorites.length }}
          groups={favorites}
          onPlay={onPlay}
          isActive={false}
        />
      )}

      {empty && (
        <div className="rounded-3xl border border-white/10 bg-white/[0.03] px-6 py-10 text-center">
          <Play size={30} className="mx-auto mb-3 text-violet-300" aria-hidden="true" />
          <h2 className="text-base font-black text-white">Nada assistido ainda</h2>
          <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-ink-400">
            Abra um canal ao vivo ou um filme. O que você assistir e favoritar aparece aqui, em qualquer aparelho conectado a este backend.
          </p>
        </div>
      )}

      <footer aria-label="Plataformas">
        <h2 className="mb-3 flex items-center gap-2 text-[10px] font-black uppercase tracking-[0.2em] text-ink-500">
          Plataformas <span className="rounded-full border border-white/10 px-2 py-0.5 font-mono tracking-normal text-ink-400">v{VERSION}</span>
        </h2>
        <div className="grid gap-2 sm:grid-cols-2 desktop:grid-cols-4">
          {platforms.map(platform => {
            const Icon = platform.icon
            return (
              <button
                key={platform.name}
                type="button"
                onClick={platform.run}
                className="group flex min-h-16 items-center gap-3 rounded-2xl border border-white/10 bg-[#0d0d1a]/85 px-4 py-3 text-left transition hover:border-violet-300/30 hover:bg-[#121225] focus:outline-none focus:ring-2 focus:ring-violet-400/50"
              >
                <span className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl border border-white/10 bg-black/25 text-violet-200">
                  <Icon size={19} strokeWidth={1.8} aria-hidden="true" />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-black text-white">{platform.name}</span>
                  <span className="block truncate text-[11px] text-ink-400">{platform.environment}</span>
                </span>
                <span className="sr-only">{platform.action}</span>
                <ArrowUpRight size={15} className="flex-shrink-0 text-ink-500 transition group-hover:text-violet-200" aria-hidden="true" />
              </button>
            )
          })}
        </div>
      </footer>
    </section>
  )
}

function ResumeCard({ entry, onPlay }: { entry: VodProgress; onPlay: () => void }) {
  const percent = Math.min(100, Math.round((entry.position / entry.duration) * 100))
  return (
    <button
      type="button"
      onClick={onPlay}
      aria-label={`Continuar ${entry.channel.title} de ${formatPlaybackClock(entry.position)}`}
      className="group w-40 flex-shrink-0 overflow-hidden rounded-xl border border-white/[0.08] bg-[#101018] text-left transition hover:border-amber-300/40 focus:outline-none focus:ring-2 focus:ring-amber-300/50"
    >
      <div className="relative aspect-[2/3] overflow-hidden bg-[radial-gradient(circle_at_top,#292536,#0a0a10_68%)]">
        {entry.channel.logo
          ? <img src={entry.channel.logo} alt="" loading="lazy" className="h-full w-full object-cover" />
          : <div className="flex h-full items-center justify-center text-3xl font-black text-white/15">{entry.channel.title.slice(0, 1)}</div>}
        <div className="absolute inset-x-0 bottom-0 h-1 bg-white/15">
          <div className="h-full bg-amber-300" style={{ width: `${percent}%` }} />
        </div>
      </div>
      <div className="p-2.5">
        <div className="line-clamp-2 text-xs font-black leading-tight text-white">{entry.channel.title}</div>
        <div className="mt-1 text-[10px] text-ink-400">{formatPlaybackClock(entry.position)} de {formatPlaybackClock(entry.duration)}</div>
      </div>
    </button>
  )
}
