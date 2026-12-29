import { useEffect, useMemo, useState } from 'react'
import { ExternalLink, Play } from 'lucide-react'
import { fetchAddonStreams, fetchAddonSubtitles } from '@/api/client'
import type { AddonReport, AddonStream, AddonSubtitle } from '@/api/client'
import type { Channel, ChannelVariant, SubtitleTrack, TitleRef } from '@/types'
import { addonProgressKey, audioPreference, bingeGroupFor, rememberBingeGroup } from '@/lib/addonPreferences'

// ADD-03/ADD-06: os streams que os addons do usuário têm para um título,
// agrupados por addon, com as legendas que eles oferecem. Serve à ficha de um
// título de addon e à ficha do Cinema próprio (pelo id do IMDb).

export interface SourceTitle {
  /** Id que identifica o que toca: o do filme ou o do episódio. */
  id: string
  name: string
  poster: string
  genre: string
  /** `live`: canal ao vivo (guia no player, sem progresso). */
  kind: 'movie' | 'episode' | 'live'
  /** ADD-11: série, temporada e ids, para o progresso e o próximo episódio. */
  ref?: TitleRef
}

interface Props {
  type: string
  id: string
  /** Outros ids do mesmo título (`tmdb:603`). */
  alt?: string[]
  title: SourceTitle
  heading?: string
  /** Sem addon para o título, a seção some em vez de avisar. */
  quiet?: boolean
  /** URL que a ficha já toca pelo botão principal; não entra na lista. */
  excludeUrl?: string
  /**
   * Id da série, quando o título é um episódio: o `bingeGroup` do stream que
   * tocar fica lembrado para o próximo episódio sair da mesma fonte.
   */
  series?: string
  /**
   * `variants`: os outros streams que tocam, para o player oferecer a troca de
   * fonte e cair no próximo quando o escolhido falha.
   */
  onPlay: (channel: Channel, variants?: ChannelVariant[]) => void
  onSubtitles?: (tracks: SubtitleTrack[]) => void
}

/** Fontes que não são HTTP: o selo diz de onde vêm (ADD-21). */
const KIND_LABEL: Partial<Record<AddonStream['kind'], string>> = { acestream: 'AceStream', nzb: 'Usenet' }

const AUDIO_LABEL: Record<string, string> = { dub: 'Dublado', leg: 'Legendado', dual: 'Dual áudio' }

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function formatSize(bytes: number | null): string {
  if (!bytes) return ''
  const gib = bytes / 1024 ** 3
  return gib >= 1 ? `${gib.toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`
}

/** Legendas do stream primeiro, depois as dos addons de legenda, sem repetir. */
export function subtitleTracks(stream: AddonSubtitle[], shared: AddonSubtitle[], names: Record<string, string>): SubtitleTrack[] {
  const seen = new Set<string>()
  const tracks: SubtitleTrack[] = []
  for (const subtitle of [...stream, ...shared]) {
    if (seen.has(subtitle.url)) continue
    seen.add(subtitle.url)
    tracks.push({
      url: subtitle.track,
      lang: subtitle.lang,
      label: subtitle.label,
      source: subtitle.addon ? names[subtitle.addon] ?? '' : '',
    })
  }
  return tracks
}

/**
 * Os streams que tocam, como fontes do mesmo título. Cada um tem id próprio: o
 * player marca por id as fontes que já falharam antes de tentar a seguinte.
 */
export function streamVariants(streams: AddonStream[], title: SourceTitle, shared: AddonSubtitle[], names: Record<string, string>, asked?: { type: string; id: string; alt?: string[] }): Map<AddonStream, ChannelVariant> {
  const variants = new Map<AddonStream, ChannelVariant>()
  for (const stream of streams) {
    const debrid = stream.debrid && stream.info_hash
      ? { debrid: { info_hash: stream.info_hash, file_idx: stream.file_idx ?? null, filename: stream.filename, name: stream.debrid.name } }
      : undefined
    const resolverId = stream.kind === 'nzb' ? stream.nzb_id : stream.ace_id
    const resolver = stream.resolver && resolverId && (stream.kind === 'nzb' || stream.kind === 'acestream')
      ? { resolver: { kind: stream.kind, id: resolverId, filename: stream.filename, name: stream.resolver.name } }
      : undefined
    if (!debrid && !resolver && (!stream.playable || !stream.url)) continue
    const index = variants.size
    // Link que vence: o player pede outro ao abrir e ao reconectar.
    const same = streams.filter(item => item.addon === stream.addon && item.name === stream.name && item.title === stream.title)
    const temporary = stream.expires && asked
      ? { temporary: { ...asked, addon: stream.addon, name: stream.name, title: stream.title, position: same.indexOf(stream) } }
      : {}
    variants.set(stream, {
      ...streamChannel(stream, title, subtitleTracks(stream.subtitles ?? [], shared, names)),
      id: `addon:${title.id}#${index}`,
      // O progresso é do título, não do stream: troca de fonte retoma do ponto.
      progress_key: addonProgressKey(title.kind, title.id),
      label: [stream.addon_name, stream.name].filter(Boolean).join(' · '),
      ...temporary,
      ...debrid,
      ...resolver,
    })
  }
  return variants
}

export function streamChannel(stream: AddonStream, title: SourceTitle, subtitles: SubtitleTrack[] = []): Channel {
  const quality = stream.quality || 'HD'
  return {
    id: `addon:${stream.addon}:${title.id}`,
    title: title.name,
    url: stream.url ?? '',
    headers: Object.keys(stream.headers).length ? stream.headers : undefined,
    clear_keys: stream.clear_keys && Object.keys(stream.clear_keys).length ? stream.clear_keys : undefined,
    logo: title.poster,
    group: 'Addons',
    source: stream.addon_name,
    quality,
    tvg_id: title.id,
    ...(title.ref ? { title_ref: title.ref } : {}),
    subtitles: subtitles.length ? subtitles : undefined,
    catalog: {
      country: '',
      language: '',
      // O player trata `linear` como ao vivo: guia pelo id do canal, sem
      // "continuar assistindo".
      kind: title.kind === 'live' ? 'linear' : title.kind,
      genre: title.genre,
      quality,
      validation_status: 'ok',
    },
  }
}

export default function AddonSources({ type, id, alt, title, heading = 'Streams', quiet = false, excludeUrl, series, onPlay, onSubtitles }: Props) {
  const [streams, setStreams] = useState<AddonStream[] | null>(null)
  const [reports, setReports] = useState<AddonReport[]>([])
  const [shared, setShared] = useState<AddonSubtitle[]>([])
  const [hidden, setHidden] = useState(0)
  const [error, setError] = useState('')
  const altKey = (alt ?? []).join('\n')
  // Lido uma vez por título: tocar um stream não reordena a lista aberta.
  const [binge] = useState(() => (series ? bingeGroupFor(series) : ''))

  useEffect(() => {
    const controller = new AbortController()
    const others = altKey ? altKey.split('\n') : []
    fetchAddonStreams(type, id, controller.signal, others, { audio: audioPreference(), binge })
      .then(res => {
        // Na ficha de um título do catálogo, a fonte que o botão já toca não se repete.
        setStreams((res.streams ?? []).filter(stream => !excludeUrl || stream.url !== excludeUrl))
        setReports(res.addons ?? [])
        setHidden(res.hidden_adult ?? 0)
      })
      .catch(e => { if (!controller.signal.aborted) { setStreams([]); setError(message(e)) } })
    fetchAddonSubtitles(type, id, controller.signal, others)
      .then(res => setShared(res.subtitles ?? []))
      .catch(() => { /* sem legendas: o título toca do mesmo jeito */ })
    return () => controller.abort()
  }, [type, id, altKey, excludeUrl, binge])

  const names = useMemo(() => Object.fromEntries(reports.map(report => [report.id, report.name])), [reports])
  const sharedTracks = useMemo(() => subtitleTracks([], shared, names), [shared, names])
  useEffect(() => { onSubtitles?.(sharedTracks) }, [sharedTracks]) // eslint-disable-line react-hooks/exhaustive-deps

  const grouped = useMemo(() => {
    const groups = new Map<string, { name: string; streams: AddonStream[] }>()
    for (const stream of streams ?? []) {
      const group = groups.get(stream.addon) ?? { name: stream.addon_name, streams: [] }
      group.streams.push(stream)
      groups.set(stream.addon, group)
    }
    return [...groups.entries()]
  }, [streams])
  const failed = reports.filter(report => report.status !== 'ok')
  const variants = useMemo(() => streamVariants(streams ?? [], title, shared, names, { type, id, ...(altKey ? { alt: altKey.split('\n') } : {}) }), [streams, title, shared, names, type, id, altKey])
  const play = (stream: AddonStream) => {
    const chosen = variants.get(stream)
    if (!chosen) return
    if (series && stream.binge_group) rememberBingeGroup(series, stream.binge_group)
    const all = [...variants.values()]
    // O escolhido primeiro: se falhar, o player segue pela ordem do servidor.
    onPlay(chosen, all.length > 1 ? [chosen, ...all.filter(variant => variant !== chosen)] : undefined)
  }

  if (quiet && !error && (streams === null || (streams.length === 0 && failed.length === 0))) return null

  return (
    <div>
      <h3 className="mb-2 text-xs font-black uppercase tracking-wider text-ink-200">{heading}</h3>
      {streams === null && <p className="text-sm text-ink-500">Consultando os addons…</p>}
      {error && <p role="alert" className="text-sm text-red-200">{error}</p>}
      {streams !== null && streams.length === 0 && !error && <p className="text-sm text-ink-500">Nenhum addon habilitado tem stream para este título.</p>}
      {grouped.map(([key, group]) => (
        <div key={key} className="mb-4">
          <div className="mb-1.5 text-[11px] font-bold text-ink-500">{group.name}</div>
          <ul className="space-y-1.5">
            {group.streams.map((stream, index) => (
              <StreamRow
                key={`${key}-${index}`}
                stream={stream}
                sameRelease={Boolean(binge) && stream.binge_group === binge}
                onPlay={() => play(stream)}
              />
            ))}
          </ul>
        </div>
      ))}
      {sharedTracks.length > 0 && <p className="text-[11px] text-ink-500">{sharedTracks.length === 1 ? '1 legenda disponível' : `${sharedTracks.length} legendas disponíveis`} no player.</p>}
      {hidden > 0 && <p className="text-[11px] text-ink-500">{hidden === 1 ? '1 fonte com cara de conteúdo adulto foi ocultada.' : `${hidden} fontes com cara de conteúdo adulto foram ocultadas.`}</p>}
      {failed.length > 0 && <p className="text-[11px] text-amber-200/70">Sem resposta: {failed.map(report => `${report.name} (${report.message})`).join('; ')}.</p>}
    </div>
  )
}

function StreamRow({ stream, sameRelease, onPlay }: { stream: AddonStream; sameRelease: boolean; onPlay: () => void }) {
  const details = [formatSize(stream.size), stream.playable && stream.web_ready === false ? 'pode precisar de conversão' : ''].filter(Boolean).join(' · ')
  const torrentDebrid = stream.info_hash ? stream.debrid : undefined
  const debrid = torrentDebrid ?? (stream.kind === 'nzb' ? stream.resolver : undefined)
  const engine = stream.kind === 'acestream' ? stream.resolver : undefined
  const external = stream.kind === 'externalUrl'
    ? stream.external_url
    : stream.kind === 'ytId' ? `https://www.youtube.com/watch?v=${stream.yt_id}` : ''
  return (
    <li className="flex items-center gap-3 rounded-xl border border-white/[0.08] bg-white/[0.03] p-2.5">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="truncate text-sm font-bold text-ink-50">{stream.name || (stream.kind === 'infoHash' ? 'Torrent' : 'Stream')}</span>
          {KIND_LABEL[stream.kind] && <span className="rounded border border-sky-400/30 px-1.5 py-0.5 text-[10px] font-bold text-sky-200">{KIND_LABEL[stream.kind]}</span>}
          {stream.quality && <span className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-[10px] font-bold text-ink-100">{stream.quality}</span>}
          {stream.audio && <span className="rounded bg-violet-400/15 px-1.5 py-0.5 text-[10px] font-bold text-violet-200">{AUDIO_LABEL[stream.audio]}</span>}
          {debrid?.cached && <span className="rounded bg-sky-400/15 px-1.5 py-0.5 text-[10px] font-bold text-sky-200" title={`Pronto na sua conta ${debrid.name}`}>Em cache</span>}
          {sameRelease && <span className="rounded bg-emerald-400/15 px-1.5 py-0.5 text-[10px] font-bold text-emerald-200">Mesma fonte do episódio anterior</span>}
        </div>
        {stream.title && <div className="line-clamp-3 whitespace-pre-line text-xs text-ink-400">{stream.title}</div>}
        {debrid
          ? <div className="mt-0.5 text-[11px] text-ink-500">{[details, debrid.cached ? `pela sua conta ${debrid.name}` : `${debrid.name} não informa se está em cache; o player pede ao abrir`].filter(Boolean).join(' · ')}</div>
          : engine
            ? <div className="mt-0.5 text-[11px] text-ink-500">{[details, 'pelo seu motor AceStream, só quando você escolher'].filter(Boolean).join(' · ')}</div>
            : (details || stream.reason) && <div className="mt-0.5 text-[11px] text-ink-500">{stream.reason || details}</div>}
        {stream.p2p && stream.notice && <div className="mt-0.5 text-[11px] text-amber-200/80">{torrentDebrid ? `Se o debrid falhar: ${stream.notice}` : stream.notice}</div>}
      </div>
      {stream.playable || debrid || engine
        ? <button onClick={onPlay} aria-label={`Assistir ${stream.name || 'stream'}`} className="flex min-h-10 flex-shrink-0 items-center gap-1.5 rounded-lg bg-violet-400 px-3 text-xs font-black text-black transition hover:bg-violet-300"><Play size={14} fill="currentColor" />Assistir</button>
        : external
          ? <a href={external} target="_blank" rel="noreferrer noopener" className="flex min-h-10 flex-shrink-0 items-center gap-1.5 rounded-lg border border-white/15 px-3 text-xs font-black text-ink-100 transition hover:bg-white/10"><ExternalLink size={14} />Abrir fora</a>
          : <span className="flex-shrink-0 rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] font-bold text-ink-500">Indisponível</span>}
    </li>
  )
}
