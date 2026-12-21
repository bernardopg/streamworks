import { livePlaylists, togglePlaylist } from '@/lib/livePlaylists'
import { useEffect, useMemo, useState } from 'react'
import { Check, Copy, Download, ListMusic, Search } from 'lucide-react'
import { fetchPlaylists } from '@/api/client'
import type { PublishedPlaylist } from '@/api/client'

interface Props {
  backendReady: boolean
  onChange?: () => void
}

/** Ordem das seções; o que vier fora dela (perfis antigos) fica no fim. */
const SECTION_ORDER = ['Geral', 'Brasil', 'Países', 'Regiões', 'Idiomas', 'Conteúdo', 'Serviços', 'Players']

const SECTION_HINTS: Record<string, string> = {
  Geral: 'Todos os canais ao vivo e rádios disponíveis.',
  Brasil: 'Recortes do Brasil por tipo de canal.',
  Países: 'Uma lista por país.',
  Regiões: 'Vários países juntos.',
  Idiomas: 'Agrupadas por país dentro do idioma.',
  Conteúdo: 'O mesmo tipo de canal no mundo todo, agrupado por país.',
  Serviços: 'Por origem: serviços FAST e fontes alternativas.',
  Players: 'Seleções enxutas para players com limite de canais.',
}

function sectionRank(section: string): number {
  const index = SECTION_ORDER.indexOf(section)
  return index === -1 ? SECTION_ORDER.length : index
}

function formatEntries(entries: number | null): string {
  if (entries === null) return 'ainda não gerada'
  return `${new Intl.NumberFormat('pt-BR').format(entries)} ${entries === 1 ? 'canal' : 'canais'}`
}

/** "Brasil · Esportes" → título "Esportes", contexto "Brasil". */
function splitTitle(title: string): { context: string; name: string } {
  const [context, ...rest] = title.split(' · ')
  return rest.length ? { context, name: rest.join(' · ') } : { context: '', name: title }
}

function normalize(text: string): string {
  return text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase()
}

function PlaylistRow({ playlist, active, toggle }: { playlist: PublishedPlaylist; active: boolean; toggle: () => void }) {
  const [copied, setCopied] = useState<'idle' | 'ok' | 'fail'>('idle')
  const { context, name } = splitTitle(playlist.title)
  const count = playlist.live_entries ?? playlist.entries
  const empty = !count

  useEffect(() => {
    if (copied === 'idle') return
    const timer = window.setTimeout(() => setCopied('idle'), 2000)
    return () => window.clearTimeout(timer)
  }, [copied])

  const copy = () => {
    if (!playlist.url) return
    const url = playlist.url
    const fallback = () => {
      // ponytail: sem Clipboard API (HTTP fora de localhost), o prompt deixa copiar à mão.
      window.prompt('Copie o link da playlist:', url)
      setCopied('ok')
    }
    if (!navigator.clipboard) return fallback()
    navigator.clipboard.writeText(url).then(() => setCopied('ok'), fallback)
  }

  return (
    <li className="flex flex-col gap-3 rounded-2xl border border-white/10 bg-white/[0.03] p-4 transition hover:border-white/20 xl:flex-row xl:items-center">
      <div className="min-w-0 flex-1">
        {context && context !== playlist.section && (
          <div className="text-[10px] font-black uppercase tracking-[0.2em] text-violet-300">{context}</div>
        )}
        <div className="mt-0.5 text-base font-bold text-white">{name}</div>
        {playlist.description && (
          <p className="mt-1 text-sm leading-5 text-ink-500">{playlist.description}</p>
        )}
        <div className={`mt-2 text-xs font-semibold ${empty ? 'text-amber-300' : 'text-ink-400'}`}>
          {formatEntries(count)}
        </div>
      </div>
      <div className="flex shrink-0 items-center justify-between gap-3">
        <button type="button" role="switch" aria-checked={active} aria-label={playlist.title}
          disabled={empty && !active} onClick={toggle}
          className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-white disabled:opacity-40">
          <span className={`flex h-6 w-11 items-center rounded-full p-1 ${active ? 'bg-violet-500' : 'bg-white/20'}`}>
            <span className={`h-4 w-4 rounded-full bg-white transition-transform ${active ? 'translate-x-5' : ''}`} />
          </span>
          {active ? 'Ativa' : empty ? 'Indisponível' : 'Inativa'}
        </button>
        {playlist.url && (
          <div className="flex shrink-0 gap-2">
            <button
              type="button"
              onClick={copy}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-violet-400/25 bg-violet-400/10 px-3 text-sm font-bold text-violet-100 transition hover:bg-violet-400/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50"
              aria-label={`Copiar link da playlist ${playlist.title}`}
            >
              {copied === 'ok' ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
              {copied === 'ok' ? 'Copiado' : <span className="sr-only">Copiar link</span>}
            </button>
            <a
              href={playlist.url}
              download={`${playlist.slug}.m3u`}
              className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-ink-300 transition hover:border-white/25 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50"
              aria-label={`Baixar ${playlist.title}`}
              title="Baixar arquivo .m3u"
            >
              <Download size={16} aria-hidden="true" />
            </a>
          </div>
        )}
      </div>
    </li>
  )
}

/** Seleção local dos canais ao vivo e exportação opcional para outros players. */
export default function PlaylistsPanel({ backendReady, onChange }: Props) {
  const [active, setActive] = useState(livePlaylists)
  const [failed, setFailed] = useState(false)
  function toggle(slug: string) {
    try {
      setActive(togglePlaylist(active, slug))
      setFailed(false)
      onChange?.()
    } catch { setFailed(true) }
  }
  const [playlists, setPlaylists] = useState<PublishedPlaylist[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [query, setQuery] = useState('')
  const [section, setSection] = useState<string>('Todas')

  useEffect(() => {
    if (!backendReady) return
    const controller = new AbortController()
    fetchPlaylists(controller.signal)
      .then(response => {
        setPlaylists(response.playlists)
        setState('ready')
      })
      .catch(() => {
        if (!controller.signal.aborted) setState('error')
      })
    return () => controller.abort()
  }, [backendReady])

  const sections = useMemo(
    () => [...new Set(playlists.map(item => item.section))].sort((a, b) => sectionRank(a) - sectionRank(b)),
    [playlists],
  )

  const grouped = useMemo(() => {
    const needle = normalize(query.trim())
    const visible = playlists.filter(item =>
      (section === 'Todas' || item.section === section)
      && (!needle || normalize(`${item.title} ${item.description}`).includes(needle)))
    return sections
      .map(name => ({ name, items: visible.filter(item => item.section === name) }))
      .filter(group => group.items.length > 0)
  }, [playlists, query, section, sections])

  return (
    <section className="min-h-full px-[var(--page-pad)] py-7 sm:py-10" aria-label="Playlists publicadas">
      <div className="mx-auto w-full max-w-5xl">
        <header className="mb-6 max-w-3xl">
          <div className="mb-2 flex items-center gap-2 text-[10px] font-black uppercase tracking-[0.24em] text-violet-300">
            <ListMusic size={14} aria-hidden="true" /> Ao vivo e rádio
          </div>
          <h1 className="text-2xl font-black tracking-tight text-white sm:text-3xl">Playlists</h1>
          <p className="mt-2 text-sm leading-6 text-ink-500">
            Escolha os canais do Ao vivo e da busca neste navegador. Combine listas ou ative a lista geral para ver todos os canais. O Cinema e os addons continuam independentes.
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-2" aria-live="polite">
            <strong className="text-sm text-white">{active.length ? 'Em uso' : 'Nenhuma lista ativa'}</strong>
            {active.map(id => <button key={id} onClick={() => toggle(id)} className="min-h-11 rounded-full border border-violet-400/30 bg-violet-500/15 px-4 text-sm text-violet-100" aria-label={`Desativar ${playlists.find(item => item.slug === id)?.title ?? id}`}>
              {playlists.find(item => item.slug === id)?.title ?? id} ×
            </button>)}
          </div>
          {failed && <p role="alert">Não foi possível salvar a seleção neste navegador.</p>}
        </header>

        <div className="mb-5 flex flex-col gap-3 xl:flex-row xl:items-center">
          <label className="relative min-w-0 flex-1">
            <span className="sr-only">Buscar playlist</span>
            <Search size={16} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-500" aria-hidden="true" />
            <input
              type="search"
              value={query}
              onChange={event => setQuery(event.target.value)}
              placeholder="Buscar por país, idioma ou conteúdo"
              className="min-h-11 w-full rounded-xl border border-white/10 bg-white/[0.04] pl-10 pr-3 text-sm text-white placeholder:text-ink-500 focus:border-violet-400/50 focus:outline-none focus:ring-2 focus:ring-violet-500/30"
            />
          </label>
        </div>

        {sections.length > 1 && (
          <div role="tablist" aria-label="Seções" className="mb-6 flex gap-2 overflow-x-auto pb-1 [mask-image:linear-gradient(to_right,black_85%,transparent)] [scrollbar-width:none] desktop:[mask-image:none] [&::-webkit-scrollbar]:hidden">
            {['Todas', ...sections].map(name => (
              <button
                key={name}
                type="button"
                role="tab"
                aria-selected={section === name}
                onClick={() => setSection(name)}
                className={`min-h-10 shrink-0 rounded-full border px-4 text-sm font-bold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50 ${
                  section === name
                    ? 'border-violet-400/50 bg-violet-500/20 text-white'
                    : 'border-white/10 bg-white/[0.03] text-ink-400 hover:text-white'
                }`}
              >
                {name}
              </button>
            ))}
          </div>
        )}

        {state === 'loading' && <p className="text-sm text-ink-500">Carregando playlists…</p>}
        {state === 'error' && (
          <p role="alert" className="text-sm text-red-300">Não foi possível carregar as playlists do backend.</p>
        )}
        {state === 'ready' && grouped.length === 0 && (
          <p className="text-sm text-ink-500">Nenhuma playlist encontrada.</p>
        )}

        <div className="space-y-8">
          {grouped.map(group => (
            <section key={group.name} aria-labelledby={`playlists-${group.name}`}>
              <div className="mb-3">
                <h2 id={`playlists-${group.name}`} className="text-lg font-black text-white">{group.name}</h2>
                {SECTION_HINTS[group.name] && <p className="text-sm text-ink-500">{SECTION_HINTS[group.name]}</p>}
              </div>
              <ul className="grid gap-3 lg:grid-cols-2">
                {group.items.map(item => <PlaylistRow key={item.slug} playlist={item} active={active.includes(item.slug)} toggle={() => toggle(item.slug)} />)}
              </ul>
            </section>
          ))}
        </div>
      </div>
    </section>
  )
}
