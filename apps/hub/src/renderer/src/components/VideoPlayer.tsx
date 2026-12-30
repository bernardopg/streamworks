import { canOpenDirect, forceProxy, omitMediaReferrer, rememberBlock } from '@/lib/directMedia'
import { useEffect, useRef, useState, useCallback } from 'react'
import {
  Play, Pause, Volume2, Volume1, VolumeX, Menu, X, Maximize, Minimize, Keyboard, ChevronRight,
  ChevronUp, ChevronDown, Undo2, Minimize2, Maximize2, PictureInPicture2, RotateCcw, RotateCw,
} from 'lucide-react'
import type Hls from 'hls.js'
import type mpegts from 'mpegts.js'
import type * as dashjs from 'dashjs'
import type { Channel, ChannelGroup, ChannelVariant, StreamProbeResult } from '@/types'

// Players carregados sob demanda (dynamic import) para tirar ~2MB do bundle
// inicial — só baixam quando um stream do tipo correspondente é tocado.
const DOUBLE_TAP_MS = 320
const SEEK_STEP_SECONDS = 10
const SWIPE_MIN_PX = 56
const SWIPE_MAX_MS = 700

const loadHls = () => import('hls.js').then(m => m.default)
const loadMpegts = () => import('mpegts.js').then(m => m.default)
const loadDashjs = () => import('dashjs')
/** Endereço de uma fonte que o servidor resolve: conta debrid ou motor. */
const askLink = ({ debrid, resolver }: Pick<Channel, 'debrid' | 'resolver'>, signal: AbortSignal) => resolver
  ? resolveStream(resolver, signal)
  : resolveDebrid(debrid!, signal)
import ChannelLogo from './ChannelLogo'
import QualityBadge from './QualityBadge'
import CountryBadge from './CountryBadge'
import SeekBar from './SeekBar'
import { audioOptions, preferredAudio, watchNativeAudio, type AudioMenu, type AudioOption, type RawAudioTrack } from '@/lib/audioTracks'
import AudioTrackControl from './AudioTrackControl'
import SubtitleControl from './SubtitleControl'
import { proxyUrl, hlsTsProxyUrl, hlsTranscodeProxyUrl, fetchChannels, apiPlay, isElectron, isServerStream, releaseAcestream, resolveDebrid, resolveStream } from '@/api/client'
import { probeStream } from '@/lib/streamProbe'
import { LIVE_REOPEN_CONVERTED_MS, LIVE_REOPEN_TIMEOUT_MS, LiveSession, whenOnline } from '@/lib/liveRecovery'
import { holdForMpv, releaseServerMpv } from '@/lib/mpvEngineSession'
import { renewTemporaryUrl } from '@/lib/temporaryStream'
import { useRemoteProgress } from '@/hooks/useRemoteProgress'
import { formatPlaybackClock } from '@/lib/format'
import { displayTitle, friendlySourceName, resolutionLabel, sourceLabels } from '@/lib/display'
import { formatClock, useGuide } from '@/lib/guide'
import { isAppleMobile, useMediaQuery } from '@/lib/media'
import { progressEntry } from '@/lib/vod'
import { createScrobbler } from '@/lib/tracking'
import { appleNativeShowsVideo, hlsJsDropsTrack, sourcePlaylistState, watchNativePicture } from '@/lib/hlsCodecs'
import * as presentation from '@/lib/videoPresentation'
import { useAppContext } from '@/context/AppContext'
import { usePlayerKeyboard } from './usePlayerKeyboard'
import { deferEffect } from '@/lib/deferEffect'
import { beforePageHide, errorClass, reportPlayback, type PlaybackKind } from '@/lib/playbackReport'
import { WatchMeter } from '@/lib/watchMeter'

// Erro de keySystem do dash.js: sem CDM/licença nenhuma tentativa extra ajuda,
// então o player pula o retry pelo proxy e avisa direto.
/**
 * ADD-18: chaves ClearKey (`KID -> chave`, em hexadecimal) no formato que o
 * dash.js espera: base64url sem preenchimento. ClearKey é chave publicada
 * junto do fluxo, não DRM com servidor de licença; o Chromium do Electron a
 * decodifica sem CDM externo.
 */
export function clearKeyProtection(keys: Record<string, string> | undefined): { 'org.w3.clearkey': { clearkeys: Record<string, string> } } | null {
  const pairs = Object.entries(keys ?? {})
  if (!pairs.length) return null
  const encode = (hex: string) => {
    const bytes = hex.match(/.{2}/g)?.map(pair => String.fromCharCode(parseInt(pair, 16))).join('') ?? ''
    return btoa(bytes).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
  }
  const clearkeys: Record<string, string> = {}
  for (const [kid, key] of pairs) {
    if (!/^[0-9a-f]{32}$/i.test(kid) || !/^[0-9a-f]{32}$/i.test(key)) return null
    clearkeys[encode(kid)] = encode(key)
  }
  return { 'org.w3.clearkey': { clearkeys } }
}

const isDrmError = (event: unknown): boolean => {
  const error = (event as { error?: unknown } | undefined)?.error
  const message =
    typeof error === 'string'
      ? error
      : ((error as { message?: string } | undefined)?.message ?? '')
  return /key ?system|drm|licen[sc]e/i.test(message)
}

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'textarea:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

// mpegts.js: flood de "pts overlapped" (TSDemuxer) indica PTS de áudio do
// source não-monotônico — canal severamente degradado. Limiar conservador:
// 150 avisos numa janela fixa de 3 s (~50/s) dispara um banner não-bloqueante.
// Não derruba o playback; só sugere troca de canal/fonte.
const PTS_OVERLAP_NEEDLE = 'pts overlapped'
const PTS_OVERLAP_WINDOW_MS = 3000
const PTS_OVERLAP_THRESHOLD = 150

// destroy() sozinho zera o estado interno do mpegts.js enquanto callbacks do
// MSEController ainda estão na fila — daí o "Cannot read properties of null
// (reading 'notifyBufferedPositionChanged')". A ordem pause → unload →
// detachMediaElement → destroy desliga as fontes antes de liberar o estado.
// Teto de fontes tentadas automaticamente. Cada tentativa custa até ~25s de
// timeout; percorrer as seis variantes de um canal popular deixaria o usuário
// dois minutos e meio olhando para um spinner.
const MAX_AUTO_SOURCE_FALLBACKS = 3
// Cobre as seis reconexões do relay e do FFmpeg (~10 s de espera somada).
const LIVE_STALL_TIMEOUT_MS = 12000
// HLS e DASH direto da origem não têm relay reconectando por trás.
const DIRECT_STALL_TIMEOUT_MS = 8000
/** MPD, licença e primeiro segmento, com as repetições do dash.js. */
const DASH_OPEN_TIMEOUT_MS = 15000
// Imagem parada e origem recusando os pedidos: não há o que esperar.
const REFUSED_STALL_TIMEOUT_MS = 2000
// Programa gravado publicado como canal: chegar ao fim é normal.
const RECORDED_MIN_SECONDS = 600
const LIVE_GAP_JUMP_MAX_S = 5
// Atraso extra tolerado depois de uma travada antes de voltar à borda.
const LIVE_CATCHUP_SLACK_S = 8
/** Pausa do Chromium ao ocultar a janela: medida em 2 a 6 ms. */
const HIDDEN_PAUSE_MS = 1000
const RECONNECT_NOTE = ' · reconectando ao vivo'
/** Espera por dados antes de avisar que o vídeo parou para carregar. */
const BUFFERING_NOTICE_MS = 400
/** Sessão mais curta que isto não vira relato de travadas. */
const MIN_WATCH_MS = 1000

function destroyMpegts(player: mpegts.Player): void {
  try {
    player.pause()
    player.unload()
    player.detachMediaElement()
  } catch {
    // player já parcialmente desmontado; destroy() abaixo termina o serviço
  }
  try {
    player.destroy()
  } catch {
    // idem
  }
}

// dash.js lança a string crua 'MediaPlayer not initialized!' — não um Error —
// sempre que um método é chamado antes de initialize() terminar, e destroy()
// passa por attachView(), que é um deles. Sem este guarda a exceção escapava de
// dentro do fallback: virava unhandled rejection sem stack, a cadeia de
// recuperação nunca rodava e o canal ficava preto e mudo (reproduzido com o MPD
// Widevine do SporTV 2, que é o primeiro item do histórico ao abrir o app).
function destroyDash(player: dashjs.MediaPlayerClass | null): void {
  if (!player) return
  try {
    player.destroy()
  } catch {
    // Player criado e nunca inicializado: não há recurso a liberar.
  }
}

function getFocusableElements(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
    .filter(el => el.tabIndex >= 0)
    .filter(el => el.getClientRects().length > 0)
}

interface Props {
  channel: Channel
  mode: 'inline' | 'mpv'
  variants?: ChannelVariant[]
  onClose: () => void
  onSwitchMode: (mode: 'inline' | 'mpv') => void
  onPlay: (channel: Channel, mode?: 'inline' | 'mpv', variants?: ChannelVariant[]) => void
  /** Mini-player no canto, com a biblioteca navegável por trás. */
  minimized?: boolean
  onToggleMinimize?: () => void
  /** Canal anterior/próximo da lista que abriu o player (ausente: sem zapping). */
  onZap?: (direction: 1 | -1) => void
  /** Volta ao canal assistido antes deste. */
  onLastChannel?: () => void
  /** Lista que abriu o player: os canais vizinhos, para trocar sem sair dele. */
  neighbours?: ChannelGroup[]
}

/** Canais vizinhos à mostra no painel do player. */
export const NEIGHBOUR_LIMIT = 12

/** Grava a posição de filmes/episódios a cada intervalo (e ao fechar). */
const VOD_PROGRESS_INTERVAL_MS = 5000

type Status = 'probing' | 'loading' | 'playing' | 'error' | 'mpv'
type StreamKind = 'hls' | 'mpegts' | 'progressive' | 'external' | 'dash' | 'unknown'

function urlPath(url: string): string {
  try {
    return new URL(url).pathname.toLowerCase()
  } catch {
    return url.split(/[?#]/)[0].toLowerCase()
  }
}

function hasAnySuffix(url: string, suffixes: string[]): boolean {
  const path = urlPath(url)
  return suffixes.some(suffix => path.endsWith(suffix))
}

function looksHls(url: string): boolean {
  const value = url.toLowerCase()
  // `.txt`: há servidor de filmes que dá esse nome ao manifesto HLS.
  return hasAnySuffix(url, ['.m3u8', '.m3u', '.txt'])
    || /[?&](?:type|format|output)=(?:hls|m3u8?)\b/i.test(value)
    || value.includes('m3u8')
}

function looksMpegTs(url: string): boolean {
  return hasAnySuffix(url, ['.ts', '.m2ts', '.mpegts'])
    || /[?&](?:type|format|output)=(?:mpegts|mpeg-ts|ts)\b/i.test(url)
}

function looksProgressive(url: string): boolean {
  return hasAnySuffix(url, ['.mp4', '.m4v', '.webm', '.mov', '.mkv', '.avi', '.mpg', '.mpeg', '.3gp'])
}

function detectKind(url: string): StreamKind {
  const trimmed = url.trim()
  if (/^(rtmp|rtsp):\/\//i.test(trimmed)) return 'external'
  if (looksHls(trimmed)) return 'hls'
  if (looksMpegTs(trimmed)) return 'mpegts'
  if (looksProgressive(trimmed)) return 'progressive'
  if (hasAnySuffix(url, ['.mpd'])) return 'dash'
  return 'unknown'
}

/** Refina o kind usando o Content-Type real retornado pelo servidor (mais confiável que extensão). */
function detectKindFromContentType(ct: string): StreamKind | null {
  if (!ct) return null
  const base = ct.toLowerCase().split(';')[0].trim()
  if (base === 'application/vnd.apple.mpegurl' || base === 'application/x-mpegurl' || base === 'audio/x-mpegurl') return 'hls'
  if (base === 'video/mp2t' || base === 'video/mpeg' || base === 'audio/mp2t') return 'mpegts'
  if (base === 'video/mp4' || base === 'application/mp4' || base === 'video/x-m4v' || base === 'video/x-mp4') return 'progressive'
  if (base === 'video/webm' || base === 'video/ogg') return 'progressive'
  if (base === 'application/dash+xml') return 'dash'
  return null
}

function kindLabel(kind: StreamKind): string {
  switch (kind) {
    case 'hls': return 'HLS'
    case 'mpegts': return 'MPEG-TS live'
    case 'progressive': return 'Vídeo progressivo'
    case 'external': return 'Player externo'
    case 'dash': return 'DASH (MPD)'
    default: return 'Stream detectado'
  }
}

const formatPlaybackTime = formatPlaybackClock

/** Pill de estado do playback no topo do painel lateral. */
function StatusPill({ status, vod = false, waiting = false }: { status: Status; vod?: boolean; waiting?: boolean }) {
  const map: Record<Status, { label: string; cls: string; dot: string; pulse?: boolean }> = {
    probing: { label: 'Verificando', cls: 'border-amber-400/25 bg-amber-400/10 text-amber-200', dot: 'bg-amber-300', pulse: true },
    loading: { label: 'Conectando', cls: 'border-violet-400/25 bg-violet-400/10 text-violet-200', dot: 'bg-violet-300', pulse: true },
    playing: { label: vod ? 'Reproduzindo' : 'Ao vivo', cls: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-200', dot: 'bg-emerald-300', pulse: true },
    error: { label: 'Falha', cls: 'border-red-400/25 bg-red-400/10 text-red-300', dot: 'bg-red-400' },
    mpv: { label: 'No mpv', cls: 'border-sky-400/25 bg-sky-400/10 text-sky-200', dot: 'bg-sky-300' },
  }
  const s = status === 'playing' && waiting ? { ...map.loading, label: 'Carregando' } : map[status]
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[10px] font-black uppercase tracking-[0.22em] ${s.cls}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${s.dot} ${s.pulse ? 'animate-pulse' : ''}`} />
      {s.label}
    </span>
  )
}

function probeFailureMessage(probe: StreamProbeResult, kind: StreamKind): string {
  if (probe.status) {
    if (probe.status >= 500) {
      const jsonHint = probe.status === 500
        ? ' (servidor retornou JSON de erro — pode ser limite de conexões ou credenciais expiradas)'
        : ''
      return `Servidor retornou HTTP ${probe.status}${jsonHint}. O source está fora do ar ou a assinatura expirou. Tente outro canal ou rode uma nova validação.`
    }
    if (probe.status === 401) {
      return `HTTP 401 — autenticação necessária. O link exige credenciais ou token. Verifique se a assinatura IPTV está ativa.`
    }
    if (probe.status === 403) {
      return `HTTP 403 — acesso negado. O servidor bloqueou este IP, referer ou ambiente. Alguns servidores bloqueiam acessos que não vêm de um STB físico.`
    }
    if (probe.status === 404) {
      return `HTTP 404 — link não encontrado. O canal foi removido ou o ID expirou. Rode uma nova validação para atualizar.`
    }
    if (probe.status === 406) {
      return `HTTP 406 — token de sessão expirado ou inválido. Estes links usam tokens rotativos que vencem rápido; a entrada na playlist está velha. Rode uma nova validação/atualização para renovar os tokens.`
    }
    if (probe.status === 410) {
      return `HTTP 410 — link permanentemente removido. Rode uma nova validação.`
    }
    return `Servidor respondeu HTTP ${probe.status}. O player não vai insistir para evitar loop de conecta/desconecta.`
  }
  if (probe.error) {
    const code = (probe as StreamProbeResult & { errorCode?: string }).errorCode
    if (code === 'not_in_catalog') return `O backend recusou a URL porque ela não está no catálogo publicado. Atualize a biblioteca; se persistir, a geração do catálogo e a do backend divergem.`
    if (code === 'timeout') return `Timeout — a origem não respondeu em ${PROBE_TIMEOUT_LABEL}. O servidor pode estar sobrecarregado ou geograficamente distante.`
    if (code === 'refused') return `Conexão recusada — o servidor não está respondendo na porta do stream. O serviço pode estar fora do ar.`
    if (code === 'dns') return `Host não encontrado — falha de DNS. O domínio pode ter mudado ou estar fora do ar.`
    if (code === 'reset') return `Conexão resetada pelo servidor antes de entregar dados.`
    if (code === 'tls') return `Erro de certificado TLS. O servidor HTTPS tem certificado inválido ou expirado.`
    return `Falha de rede ao validar a origem: ${probe.error}. ${kind === 'mpegts' ? 'Streams live costumam cair quando a fonte está instável.' : ''}`
  }
  return 'A fonte não respondeu de forma reproduzível.'
}

function inSeekableRange(ranges: TimeRanges, time: number) {
  for (let i = 0; i < ranges.length; i++) {
    if (time >= ranges.start(i) && time < ranges.end(i)) return true
  }
  return false
}

const PROBE_TIMEOUT_LABEL = '8s'

export default function VideoPlayer({
  channel, mode, variants, onClose, onSwitchMode, onPlay,
  minimized = false, onToggleMinimize, onZap, onLastChannel, neighbours,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  const prevActiveRef = useRef<HTMLElement | null>(null)
  const videoRef = useRef<HTMLVideoElement>(null)
  const hlsRef = useRef<Hls | null>(null)
  const mpegtsRef = useRef<mpegts.Player | null>(null)
  const dashRef = useRef<dashjs.MediaPlayerClass | null>(null)
  const loadSeqRef = useRef(0)
  // A mesma instância substitui sua sessão ao zapear, sem afetar outra aba.
  // getRandomValues também funciona no HTTP da rede local.
  const [clientId] = useState(() => Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, '0')).join(''))
  // A saída convertida começa em zero mesmo quando o arquivo começa em outro ponto.
  const vodWindow = useRef<{ offset: number; total: number } | null>(null)
  const initialResume = useRef(0)
  // Faixa de áudio do arquivo convertido: quem a escolhe é o FFmpeg, então ela
  // atravessa os saltos e as reaberturas do mesmo endereço.
  const vodAudio = useRef<{ url: string; options: AudioOption[]; index: number } | null>(null)
  // Fontes já tentadas para o canal atual, para o failover automático não
  // voltar a uma que acabou de falhar.
  const triedSourcesRef = useRef<Set<string>>(new Set())
  const liveSessionRef = useRef(new LiveSession())
  // Links que vencem já abertos aqui: repetir um deles só repete a falha.
  const openedLinksRef = useRef<Set<string>>(new Set())
  // ADD-10: o endereço aberto agora, para o progresso do servidor remoto.
  const playingUrlRef = useRef('')
  // Reabre a fonte atual a partir de um temporizador, sem recriar o callback.
  const reloadRef = useRef<(jump?: { offset: number; total: number }) => void>(() => {})
  // AUD-19: a tentativa atual (abrir o canal ou "Tentar novamente"). Ela
  // atravessa a troca automática de fonte e relata uma vez: abriu ou não.
  const attemptRef = useRef<{ start: number; reported: boolean }>({ start: 0, reported: false })
  // PIPE-08: travadas e trocas de fonte da tentativa, do primeiro quadro ao fim.
  const watchRef = useRef<{ meter: WatchMeter; kind: PlaybackKind }>({ meter: new WatchMeter(), kind: 'live' })
  // Quem pediu a carga em curso: o próprio player (queda, fonte ruim) ou um
  // gesto do usuário, cuja espera não é travada da transmissão.
  const autoLoadRef = useRef(false)
  const gestureLoadRef = useRef(false)
  const seekWaitRef = useRef(false)
  const [status, setStatus] = useState<Status>('loading')
  const [errorMsg, setErrorMsg] = useState('')
  const [connectionNote, setConnectionNote] = useState('')
  // ADD-07: pedido do link ao debrid. O link fica só na memória do player.
  const [debrid, setDebrid] = useState<{ id: string; phase: 'asking' | 'ready' | 'cancelled'; url: string } | null>(null)
  const debridLinkRef = useRef<{ id: string; url: string } | null>(null)
  // ADD-21: transmissão aberta no motor AceStream; quem abriu também encerra.
  const acestreamRef = useRef('')
  const releaseEngine = useCallback((leaving = false) => {
    if (acestreamRef.current) releaseAcestream(acestreamRef.current, leaving)
    acestreamRef.current = ''
  }, [])
  const cancelDebridRef = useRef<() => void>(() => {})
  const debridPhase = debrid?.id === channel.id ? debrid.phase : null
  const [volume, setVolume] = useState(() => {
    try { return parseFloat(localStorage.getItem('iptv_volume') ?? '1') || 1 } catch { return 1 }
  })
  const [muted, setMuted] = useState(() => localStorage.getItem('iptv_muted') === '1')
  const [fullscreen, setFullscreen] = useState(false)
  const [showShortcuts, setShowShortcuts] = useState(false)
  const [hlsLevels, setHlsLevels] = useState<Array<{height: number, bitrate: number}>>([])
  const [hlsCurrentLevel, setHlsCurrentLevel] = useState<number>(-1)
  const [currentBitrate, setCurrentBitrate] = useState<number>(0)
  const [audioMenu, setAudioMenu] = useState<AudioMenu | null>(null)
  const [altSourcesState, setAltSources] = useState<{ channelId: string; list: Channel[] }>({ channelId: '', list: [] })
  // Alternativas só valem em erro e para o canal que as pediu (derivado).
  const altSources = status === 'error' && altSourcesState.channelId === channel.id
    ? altSourcesState.list
    : []
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [controlsVisible, setControlsVisible] = useState(true)
  const [paused, setPaused] = useState(false)
  // O motor já abriu, mas o vídeo está parado à espera de dados.
  const [buffering, setBuffering] = useState(false)
  const [playbackPosition, setPlaybackPosition] = useState(0)
  const [playbackDuration, setPlaybackDuration] = useState(0)
  const [streamNote, setStreamNote] = useState('')
  // iOS só deixa tocar com som dentro do toque; o play() chega depois do probe
  // (fora do gesto). Toca mudo e oferece "Ativar som" em vez de ficar parado.
  const [autoplayMuted, setAutoplayMuted] = useState(false)
  // O banner de degradação é dispensável; enquanto a fonte estiver ruim o
  // contador voltaria a atingir o limiar e o reexibiria a cada 3 s.
  const streamNoteDismissedRef = useRef(false)
  // Listeners registrados por carga que não pertencem a nenhum player (log
  // global do mpegts.js, evento error do <video>). destroyPlayers precisa
  // removê-los na troca de canal — o <video> é o mesmo elemento entre cargas.
  const loadCleanupRef = useRef<Array<() => void>>([])
  /** Escuta de pausa e play da carga atual; sobrevive às reaberturas dela. */
  const pauseWatchRef = useRef<() => void>(() => {})
  /** Devolve o mudo trocado por volume zero com a janela oculta; `null` sem troca pendente. */
  const restoreSoundRef = useRef<(() => void) | null>(null)
  const hideTimerRef = useRef<number | null>(null)
  const { mpvAvailable, vodProgressFor, saveVodProgress, flushVodProgress } = useAppContext()
  const address = (debrid?.id === channel.id && debrid.url) || channel.url
  const streamKind = detectKind(address)
  const isVod = ['movie', 'episode', 'recording'].includes(channel.catalog?.kind ?? '')
  const [videoHeight, setVideoHeight] = useState(0)
  const [pictureInPicture, setPictureInPicture] = useState(false)
  const guide = useGuide(isVod ? undefined : channel.tvg_id || undefined)
  const title = channel.card_name || displayTitle(channel.title)
  const resolution = resolutionLabel(videoHeight)
  // Linha do cabeçalho para quem assiste: programa atual ou "Ao vivo · 720p".
  // Content-Type, HTTP e transporte ficam na gaveta (bloco "Conexão").
  const headerSubtitle = guide?.now
    ? `Agora: ${guide.now.title} · até ${formatClock(guide.now.stop)}`
    : [isVod ? 'Sob demanda' : 'Ao vivo', resolution].filter(Boolean).join(' · ')
  const variantLabels = variants ? sourceLabels(variants) : []

  // Auto-hide dos controles (estilo YouTube/Netflix): mostra ao mexer o mouse,
  // some após 3s parado. Fica fixo enquanto pausado, drawer aberto ou hover nos controles.
  // Celular e tablet em pé: o vídeo 16:9 fica no topo e as informações do canal
  // ocupam o resto da tela, em vez de uma faixa de vídeo entre duas áreas
  // pretas. O erro mantém a tela cheia: o painel de alternativas não cabe em 16:9.
  const portrait = useMediaQuery('(max-width: 1024px) and (orientation: portrait)')
  const stage = portrait && !minimized && mode === 'inline' && status !== 'error'
  // Mini-player no celular: uma barra acima das abas. O cartão 16:9 de quase
  // toda a largura cobria um terço da tela e ficava por cima das folhas.
  const dock = useMediaQuery('(max-width: 639px)') && minimized
  const drawerShown = drawerOpen && !stage
  const keepControls = drawerShown || paused || showShortcuts || status !== 'playing'
  const revealControls = useCallback(() => {
    setControlsVisible(true)
    if (hideTimerRef.current) window.clearTimeout(hideTimerRef.current)
    hideTimerRef.current = window.setTimeout(() => setControlsVisible(false), 3000)
  }, [])

  // Entrar/sair do modo fixo ou trocar de canal mostra os controles; ajuste
  // feito no render (estado derivado), o efeito só agenda o auto-hide.
  const [controlsContext, setControlsContext] = useState({ keep: keepControls, id: channel.id })
  if (controlsContext.keep !== keepControls || controlsContext.id !== channel.id) {
    setControlsContext({ keep: keepControls, id: channel.id })
    setControlsVisible(true)
  }

  useEffect(() => {
    if (hideTimerRef.current) window.clearTimeout(hideTimerRef.current)
    if (keepControls) return
    hideTimerRef.current = window.setTimeout(() => setControlsVisible(false), 3000)
    return () => { if (hideTimerRef.current) window.clearTimeout(hideTimerRef.current) }
  }, [keepControls, channel.id])

  const destroyPlayers = useCallback((resetState = true) => {
    if (hlsRef.current) { hlsRef.current.destroy(); hlsRef.current = null }
    if (mpegtsRef.current) { destroyMpegts(mpegtsRef.current); mpegtsRef.current = null }
    for (const cleanup of loadCleanupRef.current.splice(0)) cleanup()
    destroyDash(dashRef.current)
    dashRef.current = null
    releaseEngine()
    const video = videoRef.current
    if (video) {
      video.pause()
      video.removeAttribute('src')
      video.load()
    }
    if (resetState) {
      setHlsLevels([])
      setHlsCurrentLevel(-1)
      setCurrentBitrate(0)
      setAudioMenu(null)
    }
  }, [releaseEngine])

  /** Relata o que houve desde o primeiro quadro e zera a conta. */
  const closeWatch = useCallback(() => {
    const { meter, kind } = watchRef.current
    watchRef.current = { meter: new WatchMeter(), kind }
    const watch = meter.finish()
    // Zapear passa por canais em menos de um segundo; não há o que medir.
    if (watch && watch.watchedMs + watch.stalledMs >= MIN_WATCH_MS) {
      reportPlayback({ kind, outcome: 'ended', watch })
    }
  }, [])

  const loadInline = useCallback(async (fresh = false, jump?: { offset: number; total: number }) => {
    const video = videoRef.current
    if (!video) return

    const seq = ++loadSeqRef.current
    if (fresh) {
      closeWatch()
      attemptRef.current = { start: performance.now(), reported: false }
    }
    gestureLoadRef.current = !autoLoadRef.current
    autoLoadRef.current = false
    destroyPlayers()
    vodWindow.current = jump ?? null
    setStatus('probing')
    setErrorMsg('')
    setConnectionNote('Verificando se a origem responde antes de abrir o player...')
    setStreamNote('')
    streamNoteDismissedRef.current = false

    let url = channel.url.trim()
    // TS original quando o probe trocou para o HLS da mesma origem.
    let negotiatedFrom: string | null = null
    let kind = detectKind(url)
    let playbackContext: string | undefined
    let proxied = proxyUrl(url)

    const stillCurrent = () => loadSeqRef.current === seq
    const viaEngine = channel.resolver?.kind === 'acestream'
    // AceStream é P2P: só abre quando o usuário o escolhe, nunca como reserva.
    const automatic = variants?.filter(v => v.id === channel.id || v.resolver?.kind !== 'acestream')
    const session = liveSessionRef.current
    // Programa gravado publicado como canal: pode terminar e não entra na volta ao ar.
    let recording = false
    // Sem rede nenhuma fonte abre: a espera não gasta o prazo da recuperação.
    const afterNetwork = (run: () => void, delayMs: number) => {
      if (navigator.onLine === false) session.hold()
      const cancel = whenOnline(() => {
        session.release()
        if (stillCurrent()) run()
      }, delayMs)
      loadCleanupRef.current.push(() => { cancel(); session.release() })
    }
    const showError = (msg: string, code = 'player') => {
      if (!stillCurrent()) return
      destroyPlayers()

      // Canal que já esteve no ar: volta sozinho, na melhor fonte disponível,
      // sem tela de erro. O teto de tentativas abaixo é da primeira abertura.
      if (!isVod && !recording && session.wasOnAir) {
        // Esgotados os pedidos de link, só as fontes de endereço fixo seguem na volta.
        const spent = Boolean(channel.temporary) && session.linksExhausted
        const pool = spent ? automatic?.filter(v => !v.temporary) : automatic
        const target = spent && !pool?.length ? null : session.next(pool, channel.id, session.now())
        if (target && !(spent && target.id === channel.id)) {
          const variant = variants?.find(v => v.id === target.id)
          setStatus('loading')
          setConnectionNote(navigator.onLine === false ? 'Sem rede; o canal volta com ela…' : 'A transmissão caiu; reconectando ao vivo…')
          afterNetwork(() => {
            autoLoadRef.current = true
            if (variant && variant.id !== channel.id) {
              watchRef.current.meter.switched()
              onPlay(variant, 'inline', variants)
            } else reloadRef.current()
          // Cada volta custa um pedido ao portal: elas se espaçam.
          }, target.delayMs * (channel.temporary ? Math.max(session.linksAsked, 1) : 1))
          return
        }
      }

      // O mesmo canal costuma existir em várias fontes e é comum só uma estar
      // bloqueada (403) ou fora do ar. Antes de mostrar "Fonte indisponível",
      // tenta as outras — o que o usuário faria à mão no drawer de fontes.
      triedSourcesRef.current.add(channel.id)
      const next = automatic?.find(v => !triedSourcesRef.current.has(v.id))
      if (next && triedSourcesRef.current.size <= MAX_AUTO_SOURCE_FALLBACKS) {
        setConnectionNote(
          `Fonte ${channel.source ? friendlySourceName(channel.source) : 'atual'} falhou; tentando ${next.source ? friendlySourceName(next.source) : 'próxima fonte'}…`,
        )
        autoLoadRef.current = true
        watchRef.current.meter.switched()
        onPlay(next, 'inline', variants)
        return
      }

      setStatus('error')
      if (!attemptRef.current.reported) {
        attemptRef.current.reported = true
        reportPlayback({ kind: isVod ? 'vod' : 'live', outcome: 'failed', error: code })
      }
      setConnectionNote(kindLabel(kind))
      setErrorMsg(
        triedSourcesRef.current.size > 1
          ? `${msg} (${triedSourcesRef.current.size} fontes tentadas)`
          : msg,
      )
    }

    // Os caminhos de reserva são montados na abertura e guardam o endereço de
    // então. Cada motor traduz o que recebeu para o link de agora; sem link que
    // vence o mapa fica vazio e nada muda.
    const replaced = new Map<string, string>()
    const replaceLink = (from: string, to: string) => {
      if (from === to) return
      for (const [old, now] of replaced) if (now === from) replaced.set(old, to)
      replaced.set(from, to)
    }
    const currentAddress = (address: string): string => {
      for (const [old, now] of replaced) {
        if (address === old) return now
        const [before, after] = address.split(`url=${encodeURIComponent(old)}`)
        if (after === '' || after?.startsWith('&')) return `${before}url=${encodeURIComponent(now)}${after}`
      }
      return address
    }
    // O canal foi ao ar com o link atual: ele já não serve para outra abertura.
    let aired = false
    // O link do portal vence: cada abertura e cada volta ao ar pede outro.
    const renewLink = async (): Promise<boolean> => {
      if (!channel.temporary || !session.renewLink()) return false
      const request = new AbortController()
      loadCleanupRef.current.push(() => request.abort())
      try {
        const renewed = await renewTemporaryUrl(channel.temporary, request.signal)
        if (!stillCurrent()) return false
        let address = renewed
        if (negotiatedFrom) {
          // Tocava o HLS da mesma origem: o do link novo sai de outra sonda.
          const probe = await probeStream(renewed, channel.headers, { fresh: true })
          if (!stillCurrent()) return false
          if (probe.ok && probe.playbackUrl) address = probe.playbackUrl
          replaceLink(negotiatedFrom, renewed)
          negotiatedFrom = renewed
        }
        replaceLink(url, address)
        url = address
        playingUrlRef.current = url
        proxied = proxyUrl(url, playbackContext)
        openedLinksRef.current.add(renewed)
        aired = false
        return true
      } catch { return false }
    }
    /** Passa ao próximo caminho da fonte; depois do ar, com link novo. */
    const descend = (next: () => void) => {
      if (!channel.temporary || !aired || next === finalError) { next(); return }
      void renewLink().then(renewed => {
        if (!stillCurrent()) return
        if (renewed) next()
        else finalError()
      })
    }
    if (channel.temporary) {
      if (fresh) session.resetLinks()
      const listed = url
      const renewed = await renewLink()
      if (!stillCurrent()) return
      // Sem link novo, o da ficha ainda vale uma tentativa, se ninguém o abriu.
      if (!renewed && openedLinksRef.current.has(listed)) {
        showError('O portal não entregou um link novo para este canal.')
        return
      }
      openedLinksRef.current.add(url).add(listed)
      kind = detectKind(url)
    }
    playingUrlRef.current = url

    if (channel.debrid || channel.resolver) {
      const known = debridLinkRef.current
      // Buscar no filme convertido recarrega: o link desta abertura ainda vale.
      // O do motor não: a sessão dele acabou com a carga anterior.
      if (!fresh && !viaEngine && known?.id === channel.id) url = known.url
      else {
        const request = new AbortController()
        loadCleanupRef.current.push(() => request.abort())
        cancelDebridRef.current = () => {
          if (!stillCurrent()) return
          // Desistir não é falha da fonte: nada de tentar a próxima sozinho.
          loadSeqRef.current += 1
          destroyPlayers()
          setDebrid({ id: channel.id, phase: 'cancelled', url: '' })
          setConnectionNote('Pedido cancelado')
          setErrorMsg('Você cancelou o pedido do link. Tente de novo ou escolha outra fonte.')
          setStatus('error')
        }
        setDebrid({ id: channel.id, phase: 'asking', url: '' })
        setConnectionNote(viaEngine
          ? 'Procurando participantes pelo seu motor AceStream (P2P)…'
          : `Pedindo o link à sua conta ${(channel.debrid ?? channel.resolver)!.name}…`)
        try {
          url = (await askLink({ debrid: channel.debrid, resolver: channel.resolver }, request.signal)).url
          if (!stillCurrent()) {
            // Ficou pronto junto com o cancelamento: ninguém mais o encerraria.
            if (viaEngine) releaseAcestream(url)
            return
          }
          if (viaEngine) acestreamRef.current = url
          debridLinkRef.current = { id: channel.id, url }
        } catch (error) {
          if (!stillCurrent()) return
          const reason = error instanceof Error ? error.message : String(error)
          // `url` só existe aqui com o motor de torrent ligado pelo usuário.
          if (!url) {
            setDebrid(null)
            showError(reason, viaEngine ? 'acestream' : 'debrid')
            return
          }
          setStreamNote(`${reason}. Tocando pelo motor de torrent do servidor (P2P).`)
        }
      }
      setDebrid({ id: channel.id, phase: 'ready', url })
      kind = detectKind(url)
      proxied = proxyUrl(url)
    }

    if (!url) {
      showError('Canal sem URL de reprodução.', 'sem_url')
      return
    }

    if (kind === 'external') {
      if (mpvAvailable) {
        onSwitchMode('mpv')
      } else {
        showError('RTMP/RTSP precisam de player externo. Instale mpv ou abra por outro player.', 'externo')
      }
      return
    }

    // Probe: valida se a origem responde e descobre o Content-Type real.
    // No Electron via IPC (net.request); no navegador via /api/probe do backend.
    let effectiveKind: StreamKind = kind
    let audioOnly = hasAnySuffix(url, ['.mp3', '.aac', '.m4a', '.ogg', '.opus', '.flac'])
    {
      // Cache curto de probes bons: reabrir/zapear não paga ~3 s de novo.
      const probe = await probeStream(url, channel.headers, { fresh })
      if (!stillCurrent()) return
      if (!probe.ok) {
        showError(
          probeFailureMessage(probe, kind),
          probe.status ? `probe_http_${probe.status}` : errorClass(`probe_${probe.errorCode || 'rede'}`),
        )
        return
      }

      playbackContext = probe.playbackContext
      if (probe.playbackUrl && probe.playbackUrl !== url) {
        negotiatedFrom = url
        url = probe.playbackUrl
      }
      proxied = proxyUrl(url, playbackContext)

      // Content-Type do servidor é mais confiável que a extensão da URL
      // Ex: URL termina em .ts mas servidor responde video/mp4 → usar player nativo
      if (probe.contentType) {
        // Arquivo removido costuma virar uma página com HTTP 200. Esperar o
        // player desistir dela custa uns 15 s; havendo outra fonte, passa já.
        // Na última fonte tenta mesmo assim: o servidor pode só rotular mal.
        if (isVod && kind === 'progressive' && /^text\/html(;|$)/i.test(probe.contentType)
          && automatic?.some(v => v.id !== channel.id && !triedSourcesRef.current.has(v.id))) {
          showError('A origem respondeu com uma página no lugar do vídeo.', 'probe_html')
          return
        }
        if (/^audio\/(mpeg|aac|mp4|ogg|opus|flac)(;|$)/i.test(probe.contentType)) audioOnly = true
        const ctKind = detectKindFromContentType(probe.contentType)
        if (ctKind && ctKind !== kind) {
          effectiveKind = ctKind
        }
      }

      // Algumas fontes anunciam .m3u8 mas redirecionam para MPEG-TS contínuo
      // (ex.: shorteners de IPTV). O probe no main segue redirects e devolve a
      // URL final; respeitar essa extensão evita abrir hls.js sobre bytes TS.
      if (probe.finalUrl) {
        const finalUrlKind = detectKind(probe.finalUrl)
        if (finalUrlKind !== 'unknown' && finalUrlKind !== kind) {
          effectiveKind = finalUrlKind
        }
      }

      const statusLabel = probe.status ? `HTTP ${probe.status}` : 'origem respondeu'
      const ctLabel = probe.contentType ? ` · ${probe.contentType.split(';')[0]}` : ''
      const kindInfo = negotiatedFrom
        ? ' → HLS da própria origem'
        : effectiveKind !== kind ? ` → detectado como ${kindLabel(effectiveKind)}` : ''
      setConnectionNote(`${kindLabel(kind)} · ${statusLabel}${ctLabel}${kindInfo}`)
    }

    if (!stillCurrent()) return
    setStatus('loading')

    const finalError = (reason?: string, code = 'player') => showError(
      reason ?? (
        mpvAvailable
          ? `Não consegui estabilizar este ${kindLabel(effectiveKind)} no player embutido. Se a origem estiver viva, o mpv costuma lidar melhor com streams live instáveis.`
          : `Não consegui estabilizar este ${kindLabel(effectiveKind)} no player embutido. A fonte pode estar fora do ar ou exigir um player externo.`
      ),
      code,
    )

    setAutoplayMuted(false)
    const startPlayback = () => {
      video.play().catch((err: unknown) => {
        if (!stillCurrent() || (err as { name?: string } | null)?.name !== 'NotAllowedError') return
        video.muted = true
        setAutoplayMuted(true)
        video.play().catch(() => {})
      })
    }
    // iPhone/iPad: HLS nativo (AVFoundation) antes do hls.js. É o caminho que
    // permite Picture-in-Picture, AirPlay e áudio com a tela bloqueada; o
    // hls.js sobre ManagedMediaSource fica como segunda tentativa.
    const preferNativeHls = !isElectron() && isAppleMobile()
      && video.canPlayType('application/vnd.apple.mpegurl') !== ''

    let recoverLive = finalError
    let monitoringLive = false
    // Refaz o caminho que estava tocando (motor e endereço).
    let reopenPath: ((onFail: () => void) => void) | null = null
    let reopening = false
    let stallTimeoutMs = LIVE_STALL_TIMEOUT_MS
    let originRefusing = false
    let recorded = () => false
    // Quem assiste pausou ou voltou no tempo: o atraso é escolha, não defeito.
    let pausedByUser = false
    // As pausas do próprio player, ao desmontar um motor, não contam: valem as
    // que vêm depois de um play e encontram o vídeo ainda parado.
    let playRequested = false
    let held = false
    let onHeld: ((held: boolean) => void) | null = null
    const setHeld = (value: boolean) => { if (held !== value) { held = value; onHeld?.(value) } }
    const hasAlternative = () => (automatic?.length ?? 0) > 1
    const openTimeout = (usualMs: number, reopenMs = LIVE_REOPEN_TIMEOUT_MS) => reopening && hasAlternative() ? reopenMs : usualMs
    pauseWatchRef.current()
    const onUserPlay = () => { pausedByUser = false; playRequested = !video.paused }
    // Vídeo mudo em janela oculta: quem pausa é o Chromium, que dá play na volta.
    // Os outros motores voltam à borda; a saída do FFmpeg não tem trecho à frente
    // para saltar, e cada saída somaria atraso até fechar o canal. Volume zero é
    // o mesmo silêncio, e com ele o Chromium segue tocando.
    const keepSilentLive = () => {
      if (!restoreSoundRef.current) {
        const { volume } = video
        const restore = () => {
          document.removeEventListener('visibilitychange', restore)
          restoreSoundRef.current = null
          // Volume acima de zero é escolha feita com a janela oculta: vale ela.
          if (video.volume) return
          video.muted = true
          video.volume = volume
        }
        restoreSoundRef.current = restore
        document.addEventListener('visibilitychange', restore)
      }
      video.volume = 0
      video.muted = false
      video.play().catch(() => {})
    }
    // A pausa do Chromium vem junto com a janela oculta; a que vem depois é de quem
    // assiste (tecla de mídia, por exemplo) e vale.
    let hiddenAt = -Infinity
    const onHide = () => { if (document.visibilityState === 'hidden') hiddenAt = performance.now() }
    const onUserPause = () => {
      if (!playRequested || !video.paused || video.ended) return
      if (isElectron() && monitoringLive && slowPath && !recording && video.muted
        && document.visibilityState === 'hidden' && performance.now() - hiddenAt < HIDDEN_PAUSE_MS) {
        keepSilentLive()
        return
      }
      pausedByUser = true
      setHeld(true)
    }
    video.addEventListener('play', onUserPlay)
    video.addEventListener('pause', onUserPause)
    document.addEventListener('visibilitychange', onHide)
    pauseWatchRef.current = () => {
      video.removeEventListener('play', onUserPlay)
      video.removeEventListener('pause', onUserPause)
      document.removeEventListener('visibilitychange', onHide)
    }
    // Caiu com o canal pausado: espera o play, senão ele voltaria a tocar sozinho.
    let waitingForPlay = false
    const whenPlaying = (run: () => void) => {
      if (!pausedByUser) { run(); return }
      if (waitingForPlay) return
      // Elemento em erro recusa o play sem emitir o evento.
      if (video.error) destroyPlayers(false)
      waitingForPlay = true
      session.hold()
      const release = () => { video.removeEventListener('play', resume); session.release(); waitingForPlay = false }
      const resume = () => { release(); pausedByUser = false; if (stillCurrent()) run() }
      video.addEventListener('play', resume)
      loadCleanupRef.current.push(release)
    }
    // O FFmpeg esconde se a lista da origem é ao vivo, encerrada ou gravada.
    const isConverted = (src: string) => src.includes('mode=hls-transcode') || src.includes('/stream-transcode?')
    let slowPath = false
    // Convertido a partir da lista HLS; o TS de reserva da mesma fonte não tem lista.
    let fromList = false
    const readSourceList = (src: string) => {
      fromList = effectiveKind === 'hls' && src.includes(encodeURIComponent(url))
      if (isVod || reopening || !fromList) return
      void sourcePlaylistState(proxied).then(state => {
        if (!stillCurrent()) return
        if (state === 'live') session.live.add(channel.id)
        else if (state === 'recorded' && !session.live.has(channel.id)) recording = true
      })
    }
    // Queda com o canal no ar. A origem que reinicia volta em segundos: reabrir
    // o mesmo caminho é mais rápido que descer para o relay ou o FFmpeg, e não
    // deixa o canal preso num caminho pior.
    const lost = (reason?: string, stoppedAt?: number) => {
      if (!stillCurrent()) return
      if (recorded()) recording = true
      whenPlaying(() => {
        if (!recording && reopenPath && session.dropped(session.now(), stoppedAt)) insist(reopenPath, reason)
        else recoverLive(reason)
      })
    }
    const insist = (again: (onFail: () => void) => void, reason?: string) => {
      if (!stillCurrent()) return
      destroyPlayers(false)
      playRequested = false
      recoverLive = finalError
      if (pausedByUser) {
        whenPlaying(() => insist(again, reason))
        return
      }
      const delay = session.retry(session.now(), hasAlternative(), slowPath)
      if (delay === null) {
        finalError(reason)
        return
      }
      reopening = true
      originRefusing = false
      held = false
      setStatus('loading')
      setConnectionNote(prev => prev.endsWith(RECONNECT_NOTE) ? prev : prev + RECONNECT_NOTE)
      afterNetwork(async () => {
        if (channel.temporary || viaEngine) {
          // O motor guarda o endereço antigo: outra carga pede o link e abre com ele.
          autoLoadRef.current = true
          reloadRef.current()
          return
        }
        // Pelo FFmpeg, uma lista ainda encerrada tocaria de novo os últimos
        // segundos, com cara de canal no ar.
        if (slowPath && fromList && session.live.has(channel.id)) {
          const state = await sourcePlaylistState(proxied)
          if (!stillCurrent()) return
          if (state === 'ended' || state === 'recorded') { insist(again, reason); return }
        }
        // Durante a abertura o motor pode ter migrado da origem ao proxy.
        // Uma nova tentativa deve conservar esse último transporte.
        again(() => insist(reopenPath ?? again, reason))
      }, delay)
    }
    // Fonte que era ao vivo e voltou com fim marcado: a transmissão continua
    // encerrada. Tocá-la repetiria os últimos segundos.
    const endedAtOrigin = () => !isVod && !monitoringLive && session.live.has(channel.id)
    const isRecording = () => !session.live.has(channel.id)
      && Number.isFinite(video.duration) && video.duration >= RECORDED_MIN_SECONDS
    const markReady = () => {
      if (!stillCurrent()) return
      setStatus('playing')
      setConnectionNote(prev => prev.replace(RECONNECT_NOTE, ''))
      gestureLoadRef.current = false
      watchRef.current.kind = isVod ? 'vod' : 'live'
      if (!attemptRef.current.reported) {
        attemptRef.current.reported = true
        reportPlayback({
          kind: isVod ? 'vod' : 'live',
          outcome: 'started',
          startupMs: performance.now() - attemptRef.current.start,
        })
      }
      aired = true
      if (isVod || monitoringLive) return
      monitoringLive = true
      if (recorded()) recording = true
      playRequested = !video.paused
      if (pausedByUser) setHeld(true)
      if (!recording) session.ready(session.now())
      // Distância normal até a borda; travadas somam atraso a ela.
      const edgeLag = () => video.seekable.length ? video.seekable.end(video.seekable.length - 1) - video.currentTime : 0
      const usualLag = edgeLag()
      let position = video.currentTime
      let lastProgress = session.now()
      let ownSeek = false
      const jumpTo = (time: number) => { ownSeek = true; video.currentTime = time }
      // Só para trás: os players também saltam sozinhos, sempre para a frente.
      const onSeeking = () => {
        if (!ownSeek && video.currentTime < position - 1) setHeld(true)
        ownSeek = false
      }
      const onEnded = () => { if (!recording && !recorded()) lost('A transmissão ao vivo terminou inesperadamente.') }
      const listeners = { seeking: onSeeking, ended: onEnded }
      for (const [name, run] of Object.entries(listeners)) video.addEventListener(name, run)
      const timer = window.setInterval(() => {
        if (!stillCurrent()) return
        const now = session.now()
        if (video.paused || video.seeking || Math.abs(video.currentTime - position) > 0.05) {
          // O hls.js e o mpegts.js já voltam à borda; o player da Apple não.
          if (!video.paused && now - lastProgress > 2500 && !held
            && video.dataset.streamEngine?.startsWith('native') && Number.isFinite(usualLag)
            && edgeLag() > usualLag + LIVE_CATCHUP_SLACK_S) {
            jumpTo(video.seekable.end(video.seekable.length - 1) - usualLag)
          } else if (held && !video.paused && !video.seeking && edgeLag() <= usualLag + 0.5) setHeld(false)
          position = video.currentTime
          lastProgress = now
          return
        }
        // Reconexão do proxy ou segmento perdido deixam um buraco curto no
        // buffer; o Chromium para nele em vez de saltar.
        for (let i = 0; i < video.buffered.length; i++) {
          const start = video.buffered.start(i)
          if (start > video.currentTime && start - video.currentTime < LIVE_GAP_JUMP_MAX_S) {
            jumpTo(start + 0.05)
            return
          }
        }
        const patience = originRefusing ? REFUSED_STALL_TIMEOUT_MS : stallTimeoutMs
        if (now - lastProgress >= patience) {
          const stoppedAt = lastProgress
          lastProgress = now
          lost(`A transmissão ao vivo ficou sem avançar por ${patience / 1000} segundos.`, stoppedAt)
        }
      }, 1000)
      loadCleanupRef.current.push(() => {
        window.clearInterval(timer)
        for (const [name, run] of Object.entries(listeners)) video.removeEventListener(name, run)
        monitoringLive = false
      })
    }

    const privateHeaders = Boolean(playbackContext || Object.keys(channel.headers ?? {}).length)
    const direct = (target: string, engine: 'native' | 'mse') => {
      if (privateHeaders || isServerStream(target) || !canOpenDirect(target, engine)) return false
      omitMediaReferrer()
      return true
    }
    // Troca só o transporte, sem passar por lost()/session.retry(). Uma
    // pausa ou a rede desligada continuam valendo durante a troca.
    const viaProxy = (target: string, engine: 'native' | 'mse', open: () => void) => {
      if (navigator.onLine !== false) rememberBlock(target, engine)
      playRequested = false
      originRefusing = false
      whenPlaying(() => {
        if (navigator.onLine === false) afterNetwork(() => descend(open), 0)
        else descend(open)
      })
    }

    const tryMpegTs = async (address: string, onFail: () => void, relay?: string) => {
      const mpegts = await loadMpegts()
      if (!stillCurrent()) return
      const src = currentAddress(address)
      if (!mpegts.isSupported()) {
        onFail(); return
      }
      let failed = false
      let startupTimer: number | null = null
      const clearStartupTimer = () => {
        if (startupTimer != null) {
          window.clearTimeout(startupTimer)
          startupTimer = null
        }
      }
      const failOnce = (network = false) => {
        if (failed || !stillCurrent()) return
        failed = true
        clearStartupTimer()
        video.removeEventListener('loadeddata', onLoadedData)
        for (const cleanup of loadCleanupRef.current.splice(0)) cleanup()
        if (mpegtsRef.current) { destroyMpegts(mpegtsRef.current); mpegtsRef.current = null }
        recoverLive = finalError
        if (network && relay) viaProxy(src, 'mse', () => { void tryMpegTs(relay, onFail) })
        else descend(onFail)
      }
      recoverLive = () => failOnce()
      reopenPath = fail => { void tryMpegTs(src, fail, relay) }
      stallTimeoutMs = LIVE_STALL_TIMEOUT_MS
      slowPath = false
      recorded = () => false
      const dropOrFail = () => { if (monitoringLive) lost(); else failOnce() }
      const onLoadedData = () => {
        clearStartupTimer()
        // A origem envia um cache inicial (~20 s); abre perto da borda uma vez.
        if (!isVod && video.buffered.length) {
          const edge = video.buffered.end(video.buffered.length - 1)
          if (edge - video.currentTime > 6) video.currentTime = edge - 3
        }
        markReady()
      }
      // Quando o <video> entra em erro (.error != null), o append loop do
      // mpegts.js insistiria em appendBuffer e encheria o log de "HTMLMediaElement
      // error attribute is not null". failOnce já destrói o player.
      const onMediaError = () => { dropOrFail() }
      // Saúde do stream: conta avisos "pts overlapped" do TSDemuxer numa janela
      // fixa; flood → banner de canal degradado (não derruba o playback). Com
      // enableWorker o demuxer roda em worker, mas o transmuxer reemite o log
      // no Log.emitter da thread principal, que é onde o listener vive.
      let ptsWindowStart = 0
      let ptsCount = 0
      const onMpegtsLog = (type: unknown, str: unknown) => {
        if (type !== 'warn' || typeof str !== 'string') return
        const repeatedDts = str.includes('dtsCorrection:') && str.includes('overlap.')
        if (!str.includes(PTS_OVERLAP_NEEDLE) && !repeatedDts) return
        if (streamNoteDismissedRef.current && !repeatedDts) return
        const now = Date.now()
        if (now - ptsWindowStart > PTS_OVERLAP_WINDOW_MS) { ptsWindowStart = now; ptsCount = 0 }
        ptsCount += 1
        if (ptsCount >= PTS_OVERLAP_THRESHOLD) {
          // O cache repetido pode virar DTS negativo e um salto de 2^32 ms no MSE.
          if (repeatedDts) { failOnce(); return }
          setStreamNote('Áudio com timestamps sobrepostos — fonte instável. Considere outra fonte ou canal.')
          ptsWindowStart = now
          ptsCount = 0
        }
      }
      const player = mpegts.createPlayer(
        // O worker nasce em blob: e não consegue resolver URLs relativas.
        { type: 'mpegts', url: new URL(src, window.location.href).href, isLive: !isVod },
        {
          enableWorker: true,
          // A origem reenvia ~20 s em cada abertura; limite folgado evita atraso
          // crescente sem perseguir a borda frágil de 0,5 s do padrão.
          liveBufferLatencyChasing: !isVod,
          liveBufferLatencyMaxLatency: 8,
          liveBufferLatencyMinRemain: 3,
          lazyLoad: false,
          reuseRedirectedURL: true,
          ...(relay ? { referrerPolicy: 'no-referrer' as const } : {}),
          autoCleanupSourceBuffer: true,
          // Buffer maior absorve jitter do relay local (net.fetch single-pass).
          stashInitialSize: 1024 * 384,
          autoCleanupMaxBackwardDuration: 30,
          autoCleanupMinBackwardDuration: 15,
        },
      )
      mpegtsRef.current = player
      video.dataset.streamEngine = 'mpegts'
      player.attachMediaElement(video)
      // addLogListener liga Log.ENABLE_CALLBACK; precisa vir antes do load()
      // para que o worker do transmuxer já nasça reemitindo os logs.
      mpegts.LoggingControl.addLogListener(onMpegtsLog)
      loadCleanupRef.current.push(() => mpegts.LoggingControl.removeLogListener(onMpegtsLog))
      loadCleanupRef.current.push(clearStartupTimer)
      player.on(mpegts.Events.ERROR, (type: string) => {
        if (failed || mpegtsRef.current !== player) return
        video.removeEventListener('loadeddata', onLoadedData)
        if (relay && type === 'NetworkError') failOnce(true)
        else dropOrFail()
      })
      video.addEventListener('loadeddata', onLoadedData, { once: true })
      video.addEventListener('error', onMediaError)
      loadCleanupRef.current.push(() => video.removeEventListener('error', onMediaError))
      startupTimer = window.setTimeout(() => failOnce(true), openTimeout(8000))
      player.load()
      video.play().catch((err) => {
        if (!stillCurrent()) return
        const msg = err instanceof Error ? err.message : String(err)
        if (!msg.includes('AbortError')) {
          setConnectionNote(prev => prev + ' · autoplay bloqueado, clique no vídeo para iniciar')
        }
      })
    }

    const tryHls = async (address: string, onFail: () => void, onUnsupported = onFail, relay?: string, repeated = false) => {
      const Hls = await loadHls()
      if (!stillCurrent()) return
      const src = currentAddress(address)
      if (!Hls.isSupported()) { onFail(); return }
      video.dataset.streamEngine = src.includes('/stream-transcode?') ? 'hls-ffmpeg' : 'hls'
      let failed = false
      let startupTimer: number | null = null
      const clearStartupTimer = () => {
        if (startupTimer != null) {
          window.clearTimeout(startupTimer)
          startupTimer = null
        }
      }
      const failOnce = (fallback = onFail, step = descend) => {
        if (failed || !stillCurrent()) return
        failed = true
        clearStartupTimer()
        if (hlsRef.current) { hlsRef.current.destroy(); hlsRef.current = null }
        for (const cleanup of loadCleanupRef.current.splice(0)) cleanup()
        recoverLive = finalError
        step(fallback)
      }
      // Live travado ou encerrado tenta o próximo caminho da mesma fonte.
      recoverLive = () => failOnce()
      reopenPath = fail => { void tryHls(src, fail, onUnsupported, relay) }
      const converted = isConverted(src)
      slowPath = converted
      if (converted) readSourceList(src)
      stallTimeoutMs = converted ? LIVE_STALL_TIMEOUT_MS : DIRECT_STALL_TIMEOUT_MS
      const networkFailure = () => {
        if (!relay) { failOnce(); return }
        // `viaProxy` pede o link depois de uma pausa ou da volta da rede.
        failOnce(() => viaProxy(src, 'mse', () => { void tryHls(relay, onFail, onUnsupported) }), run => run())
      }
      const webTranscode = converted && !isElectron() && src.includes(`&clientId=${clientId}`)
      const hls = new Hls({
        enableWorker: true,
        // Low-latency mantém o player na borda do buffer → trava com jitter.
        // Desligado + buffer maior = playback liso (não precisamos de latência mínima).
        lowLatencyMode: false,
        maxBufferLength: 30,
        backBufferLength: 30,
        // Desktop e web iguais: 3 segmentos da borda é o mínimo que o hls.js
        // sustenta sem rebuffer (6 s fixos ficavam dentro de um segmento de
        // 5–10 s); acima de 6 segmentos acelera até 1,05x em vez de saltar.
        liveSyncDurationCount: 3,
        liveMaxLatencyDurationCount: 6,
        maxLiveSyncPlaybackRate: 1.05,
        // Retries maiores: segmentos pelo relay local podem demorar; não desistir no 1º erro.
        // Reabrindo, o ritmo é o da recuperação, não a espera dobrada do hls.js.
        // Só o 504 de sessão viva admite outra abertura. O retry automático
        // do loader repetiria inclusive um 502 antes de nos entregar o erro.
        ...(webTranscode ? {
          manifestLoadPolicy: { default: {
            maxTimeToFirstByteMs: Infinity, maxLoadTimeMs: isVod ? 30000 : 25000,
            timeoutRetry: null, errorRetry: null,
          } },
        } : { manifestLoadingMaxRetry: reopening || relay ? 0 : 4 }),
        levelLoadingMaxRetry: relay ? 0 : 4,
        fragLoadingMaxRetry: relay ? 0 : 6,
        xhrSetup: (xhr) => { xhr.withCredentials = false },
      })
      hlsRef.current = hls
      let audioApplied = false
      loadCleanupRef.current.push(clearStartupTimer)
      hls.on(Hls.Events.LEVEL_LOADED, (_e, data) => {
        originRefusing = false
        if (converted) return
        if (data.details.live) session.live.add(channel.id)
        else if (endedAtOrigin()) failOnce(reopening ? onFail : finalError)
        else if (!session.live.has(channel.id) && data.details.totalduration >= RECORDED_MIN_SECONDS) recording = true
      })
      recorded = converted ? () => false : isRecording
      // Origem muda nem entrega o manifesto. O FFmpeg tem partida lenta: sem
      // outra fonte, o prazo dele continua contado do manifesto.
      if (relay || (reopening && (!converted || hasAlternative()))) {
        startupTimer = window.setTimeout(networkFailure, openTimeout(8000, converted ? LIVE_REOPEN_CONVERTED_MS : undefined))
      }
      hls.loadSource(src)
      hls.attachMedia(video)
      const onData = () => {
        clearStartupTimer()
        if (isElectron() && !video.videoWidth && hls.levels?.some(level => level.videoCodec?.startsWith('hvc'))) failOnce(onUnsupported)
        else markReady()
      }
      video.addEventListener('loadeddata', onData, { once: true })
      loadCleanupRef.current.push(() => video.removeEventListener('loadeddata', onData))
      hls.on(Hls.Events.MANIFEST_PARSED, (_e, data) => {
        setHlsLevels(data.levels.map(l => ({ height: l.height ?? 0, bitrate: l.bitrate ?? 0 })))
        setHlsCurrentLevel(-1)
        startPlayback()
        startupTimer ??= window.setTimeout(() => failOnce(), 8000)
      })
      hls.on(Hls.Events.AUDIO_TRACKS_UPDATED, (_e, data) => {
        const options = audioOptions(data.audioTracks)
        const pick = (index: number) => { hls.audioTrack = index }
        setAudioMenu({ options, current: hls.audioTrack, pick })
        const wanted = audioApplied ? -1 : preferredAudio(options)
        audioApplied = true
        if (wanted >= 0) pick(wanted)
      })
      hls.on(Hls.Events.AUDIO_TRACK_SWITCHING, (_e, data) => {
        setAudioMenu(menu => menu && { ...menu, current: data.id })
      })
      hls.on(Hls.Events.LEVEL_SWITCHED, (_e, data) => {
        setHlsCurrentLevel(data.level)
        const level = hls.levels[data.level]
        if (level) setCurrentBitrate(level.bitrate)
      })
      hls.on(Hls.Events.ERROR, (_e, data) => {
        if (failed || hlsRef.current !== hls) return
        if (webTranscode && data.details === 'manifestLoadError'
          && data.networkDetails && 'responseText' in data.networkDetails) {
          // O loader XHR do hls.js deixa o corpo de erro em networkDetails.
          // Uma página de erro do gateway segue os fallbacks normais.
          let code: unknown
          try { code = JSON.parse(data.networkDetails.responseText).errorCode } catch { /* sem JSON */ }
          if (data.response?.code === 504 && code === 'segment_timeout') {
            failOnce(repeated ? finalError : () => { void tryHls(src, onFail, onUnsupported, relay, true) })
            return
          }
          if (data.response?.code === 502 && (code === 'ffmpeg_start' || code === 'ffmpeg_exit' || code === 'session_closed')) {
            failOnce(finalError)
            return
          }
        }
        if (relay && data.type === Hls.ErrorTypes.NETWORK_ERROR) {
          networkFailure()
          return
        }
        // O relay TS só muda o contêiner. Um codec recusado pelo MSE
        // precisa de conversão, inclusive se o erro vier antes de BUFFER_CODECS.
        if (data.details === 'bufferIncompatibleCodecsError' || data.details === 'bufferAddCodecError') {
          failOnce(onUnsupported)
        } else if (data.fatal) {
          if (monitoringLive) lost()
          else failOnce()
        } else if (data.type === Hls.ErrorTypes.NETWORK_ERROR) originRefusing = true
      })
      // A faixa que o hls.js não conhece some sem erro: só som, ou só imagem.
      const onFragment = (_e: unknown, data: { payload: ArrayBuffer }) => {
        hls.off(Hls.Events.FRAG_LOADED, onFragment)
        if (!converted && hlsJsDropsTrack(new Uint8Array(data.payload))) failOnce(onUnsupported)
      }
      hls.on(Hls.Events.FRAG_LOADED, onFragment)
      // HEVC sem decoder no navegador (Chrome/Linux) só falharia no timeout;
      // a normalização em H.264 começa já.
      hls.on(Hls.Events.BUFFER_CODECS, (_e, data) => {
        const tracks = Object.values(data) as Array<{ container?: string; codec?: string } | undefined>
        const unsupported = tracks.some(t => t?.container && t.codec
          && window.MediaSource?.isTypeSupported && !MediaSource.isTypeSupported(`${t.container}; codecs="${t.codec}"`))
        if (unsupported) failOnce(onUnsupported)
      })
    }

    const tryNative = (address: string, onFail: () => void, timeoutMs = 10000, retries = 0, noPicture?: () => void, relay?: string) => {
      const src = currentAddress(address)
      let failed = false
      let ready = false
      // A duração da saída do FFmpeg nada diz da transmissão; só a lista HLS diz
      // se ela acabou ou se é um arquivo.
      const converted = isConverted(src)
      slowPath = converted
      if (converted) readSourceList(src)
      let startupTimer: number | null = window.setTimeout(
        () => onErr(true), openTimeout(timeoutMs, converted ? LIVE_REOPEN_CONVERTED_MS : undefined),
      )
      const clearStartup = () => {
        if (startupTimer != null) {
          window.clearTimeout(startupTimer)
          startupTimer = null
        }
        video.removeEventListener('loadeddata', onReady)
        video.removeEventListener('canplay', onReady)
      }
      const cleanup = () => {
        clearStartup()
        video.removeEventListener('error', onMediaError)
      }
      reopenPath = fail => tryNative(src, fail, timeoutMs, 0, noPicture, relay)
      recoverLive = () => {
        if (failed || !stillCurrent()) return
        for (const done of loadCleanupRef.current.splice(0)) done()
        onErr()
      }
      stallTimeoutMs = LIVE_STALL_TIMEOUT_MS
      recorded = converted ? () => false : isRecording
      const onErr = (timedOut = false) => {
        if (failed || !stillCurrent()) return
        failed = true
        cleanup()
        if (relay) {
          for (const done of loadCleanupRef.current.splice(0)) done()
          viaProxy(src, 'native', () => tryNative(relay, onFail, timeoutMs, retries, noPicture))
          return
        }
        // O vídeo nativo não expõe status nem JSON. Só o prazo local
        // esgotado repete a abertura, erro de mídia vai ao fallback.
        if (timedOut && retries > 0 && !ready) {
          setConnectionNote(prev => `${prev} · aguardando a normalização`)
          tryNative(src, onFail, timeoutMs, retries - 1, noPicture)
          return
        }
        descend(onFail)
      }
      const onMediaError = () => { if (monitoringLive && !relay) lost(); else onErr(false) }
      // Metadados não comprovam decodificação; erros posteriores ainda precisam do fallback.
      const onReady = () => {
        if (isElectron() && noPicture && !video.videoWidth) {
          onErr()
          return
        }
        if (video.duration === Infinity) {
          if (!converted) session.live.add(channel.id)
        } else if (!converted && effectiveKind === 'hls' && endedAtOrigin()) {
          failed = true
          cleanup()
          if (reopening) onFail()
          else finalError()
          return
        }
        ready = true
        clearStartup()
        markReady()
        if (!converted) loadCleanupRef.current.push(watchNativeAudio(video, setAudioMenu))
        if (!noPicture) return
        // Codec de vídeo que o aparelho não decodifica toca só o áudio, sem
        // evento de erro; o vigia de quadros troca de caminho.
        loadCleanupRef.current.push(watchNativePicture(video, () => {
          if (failed || !stillCurrent()) return
          failed = true
          cleanup()
          descend(noPicture)
        }))
      }
      loadCleanupRef.current.push(cleanup)
      video.addEventListener('error', onMediaError, { once: true })
      video.addEventListener('loadeddata', onReady, { once: true })
      video.addEventListener('canplay', onReady, { once: true })
      video.src = src
      video.dataset.streamEngine = src.includes('/stream-transcode?') ? 'native-hls-ffmpeg' : 'native'
      startPlayback()
    }

    const tryDash = async (address: string, onFail: (drm?: boolean) => void) => {
      const dashjs = await loadDashjs()
      if (!stillCurrent()) return
      const src = currentAddress(address)
      let failed = false
      // Referência local: os handlers abaixo podem disparar durante o próprio
      // initialize(), antes de dashRef receber o player. Liberar pelo ref
      // deixaria a instância viva emitindo eventos sobre o <video> do canal
      // seguinte.
      let player: dashjs.MediaPlayerClass | null = null
      let startupTimer: number | null = null
      const clearStartupTimer = () => {
        if (startupTimer != null) window.clearTimeout(startupTimer)
        startupTimer = null
      }
      const failOnce = (drm = false) => {
        if (failed || !stillCurrent()) return
        failed = true
        clearStartupTimer()
        for (const cleanup of loadCleanupRef.current.splice(0)) cleanup()
        recoverLive = finalError
        if (dashRef.current === player) dashRef.current = null
        destroyDash(player)
        player = null
        if (drm) onFail(true)
        else descend(() => onFail())
      }
      recoverLive = () => failOnce()
      reopenPath = fail => { void tryDash(src, drm => { if (drm) onFail(true); else fail() }) }
      stallTimeoutMs = DIRECT_STALL_TIMEOUT_MS
      slowPath = false
      recorded = isRecording
      try {
        player = dashjs.MediaPlayer().create()
        if (isElectron() && playbackContext) {
          // Mantém a base HTTP real do MPD; só o transporte usa iptv://.
          player.addRequestInterceptor(async request => {
            if (/^https?:/i.test(request.url)) request.url = proxyUrl(request.url, playbackContext)
            return request
          })
        }
        player.updateSettings({
          // dash.js loga cada falha de keySystem/robustness no console; o Hub
          // captura isso como erro do renderer e o buffer de logs vira ruído.
          // O fallback continua vindo dos eventos ERROR/PLAYBACK_ERROR.
          debug: { logLevel: dashjs.Debug.LOG_LEVEL_FATAL },
          streaming: {
            // Buffer generoso para absorver jitter do relay local (igual aos outros players).
            // dash.js 5 renomeou stableBufferTime para bufferTimeDefault.
            // Se o nome antigo ficar, ele é simplesmente ignorado e o player
            // usa o default — regressão silenciosa sob jitter do relay local.
            buffer: { bufferTimeAtTopQuality: 30, bufferToKeep: 30, bufferTimeDefault: 20 },
            // Live: começa perto da borda mas sem perseguir latência (evita stutter).
            delay: { liveDelay: 8 },
            // Atraso de travadas é gasto com até 5% de velocidade; acima de 20 s, salta.
            liveCatchup: { enabled: !isVod, maxDrift: 12, playbackRate: { min: 0, max: 0.05 } },
            retryAttempts: { MPD: 4, MediaSegment: 6, InitializationSegment: 4 },
          },
        })
        // Pausa e volta no tempo são de quem assiste; o dash.js as desfaria.
        onHeld = value => player?.updateSettings({ streaming: { liveCatchup: { enabled: !isVod && !value } } })
        loadCleanupRef.current.push(clearStartupTimer, () => { onHeld = null })
        player.on(dashjs.MediaPlayer.events.STREAM_INITIALIZED, () => {
          if (player?.isDynamic?.()) session.live.add(channel.id)
          else if (endedAtOrigin()) {
            if (reopening) failOnce()
            else finalError()
            return
          }
          const tracks = player?.getTracksFor('audio') ?? []
          const options = audioOptions(tracks.map(track => ({ name: track.labels?.[0]?.text, lang: track.lang })))
          const pick = (index: number) => {
            player?.setCurrentTrack(tracks[index])
            setAudioMenu({ options, current: index, pick })
          }
          const wanted = preferredAudio(options)
          if (wanted >= 0) pick(wanted)
          else setAudioMenu({ options, current: tracks.findIndex(track => track.index === player?.getCurrentTrackFor('audio')?.index), pick })
          video.play().catch(() => {})
        })
        // O manifesto aberto não prova nada: licença e segmentos ainda podem
        // falhar. No ar é o primeiro quadro.
        const onData = () => { clearStartupTimer(); markReady() }
        video.addEventListener('loadeddata', onData, { once: true })
        loadCleanupRef.current.push(() => video.removeEventListener('loadeddata', onData))
        startupTimer = window.setTimeout(() => failOnce(), openTimeout(DASH_OPEN_TIMEOUT_MS))
        player.on(dashjs.MediaPlayer.events.ERROR, (event) => {
          if (monitoringLive && !isDrmError(event)) lost()
          else failOnce(isDrmError(event))
        })
        player.on(dashjs.MediaPlayer.events.PLAYBACK_ERROR, () => { if (monitoringLive) lost(); else failOnce() })
        const protection = clearKeyProtection(channel.clear_keys)
        if (protection) player.setProtectionData(protection)
        // autoplay=true; dash.js cuida do attach e do fetch (passa pelo proxy iptv://).
        player.initialize(video, src, true)
        // Só depois de initialize() o player aceita destroy(); publicá-lo no ref
        // antes disso expõe uma instância que explode ao ser desmontada.
        dashRef.current = player
      } catch {
        failOnce()
      }
    }

    const transcodeUrl = (target: string, vod = false) => {
      const base = hlsTranscodeProxyUrl(target, vod, playbackContext)
      return isElectron() ? base : `${base}&clientId=${clientId}`
    }
    const tryNormalizedHls = (target = url) => {
      const src = transcodeUrl(target)
      setConnectionNote(prev => `${prev} · reprodução normalizada em HLS`)
      if (preferNativeHls) tryNative(src, () => tryHls(src, finalError), 25000, 1)
      else tryHls(src, () => tryNative(src, finalError, 25000, 1))
    }

    const playMpegTs = (target: string) => {
      const proxy = proxyUrl(target, playbackContext)
      // Chrome/Firefox também transmuxam TS via MSE, sem FFmpeg/segmentação.
      // Safari sem suporte e codecs incompatíveis preservam o fallback HLS.
      // live=1 libera a reconexão só para o stream principal (main e /hls-proxy).
      const liveUrl = isVod ? proxy : `${proxy}&live=1`
      const useOrigin = direct(target, 'mse')
      tryMpegTs(useOrigin ? target : liveUrl, () => isElectron()
        ? tryNative(transcodeUrl(target), finalError, 25000)
        : tryNormalizedHls(target), useOrigin ? liveUrl : undefined)
    }

    const playHls = (fallback: () => void) => {
      if (direct(url, 'mse')) void tryHls(url, fallback, fallback, proxied)
      else void tryHls(proxied, fallback)
    }
    const playNative = (fallback: () => void, timeout = 10000, noPicture?: () => void) => {
      if (direct(url, 'native')) tryNative(url, fallback, timeout, 0, noPicture, proxied)
      else tryNative(proxied, fallback, timeout, 0, noPicture)
    }

    // Trocar a faixa de um arquivo reabre a conversão no ponto em que ele está.
    const showVodAudio = () => {
      const audio = vodAudio.current
      if (audio?.url !== url) return
      setAudioMenu({
        options: audio.options,
        current: audio.index,
        pick: index => {
          if (index === audio.index) return
          audio.index = index
          const total = vodWindow.current?.total || (Number.isFinite(video.duration) ? video.duration : 0)
          reloadRef.current({ offset: (vodWindow.current?.offset ?? 0) + video.currentTime, total })
        },
      })
    }
    // O navegador toca o MP4 sem dizer quantas faixas há. Perguntar abre outra
    // conexão à origem, e algumas só aceitam uma: só quando o menu é aberto.
    const offerVodAudio = () => {
      setAudioMenu({
        options: null,
        current: 0,
        pick: () => {},
        load: async () => {
          try {
            const response = await fetch(transcodeUrl(url, true) + '&metadata=1', { signal: AbortSignal.timeout(15000) })
            const options = audioOptions(((await response.json()) as { audio?: RawAudioTrack[] }).audio ?? [])
            if (!stillCurrent() || !options.length) return false
            vodAudio.current = { url, options, index: 0 }
            showVodAudio()
            return true
          } catch {
            return false
          }
        },
      })
    }

    const playConverted = async () => {
      const base = transcodeUrl(url, true)
      let total = jump?.total ?? 0
      if (isVod && !jump) {
        const controller = new AbortController()
        const timer = setTimeout(() => controller.abort(), 8000)
        loadCleanupRef.current.push(() => controller.abort())
        try {
          const response = await fetch(base + '&metadata=1', { signal: controller.signal })
          if (response.ok && response.headers.get('content-type')?.includes('application/json')) {
            const info = await response.json()
            if (Number.isFinite(info.duration) && info.duration > 0) total = info.duration
            if (Array.isArray(info.audio) && stillCurrent() && vodAudio.current?.url !== url) {
              const options = audioOptions(info.audio)
              vodAudio.current = { url, options, index: Math.max(0, preferredAudio(options)) }
            }
          } else {
            await response.body?.cancel()
          }
        } catch {
          // Servidor anterior ou arquivo sem duração. A timeline usa a duração disponível.
        } finally {
          clearTimeout(timer)
        }
        if (!stillCurrent()) return
      }
      const resume = initialResume.current
      const offset = jump?.offset ?? (isVod && resume > 0 && resume < total - 5 ? resume : 0)
      if (isVod) vodWindow.current = { offset, total }
      const track = vodAudio.current?.url === url ? vodAudio.current.index : 0
      const at = base + (offset ? '&startMs=' + Math.round(offset * 1000) : '') + (track ? '&audio=' + track : '')
      showVodAudio()
      // Cada processo produz um fMP4 independente. Reusar a URL mistura
      // fragmentos do cache de mídia do Chromium ao reabrir o mesmo filme.
      const source = isElectron() ? at + '&session=' + crypto.randomUUID() : at
      const native = () => tryNative(source, finalError, 30000)
      if (isElectron() || preferNativeHls) native()
      else tryHls(source, native)
    }
    const desktopFallback = () => {
      if (isVod && effectiveKind === 'progressive') void playConverted()
      else tryNative(transcodeUrl(url), finalError, 25000)
    }
    if (jump) {
      await playConverted()
    } else if (audioOnly && effectiveKind !== 'hls' && effectiveKind !== 'dash') {
      // O normalizador de vídeo exige 0:v:0, ausente em rádio.
      playNative(finalError)
    } else if (effectiveKind === 'dash') {
      // A URL original mantém a base dos segmentos relativos. Com CORS
      // bloqueado, o FFmpeg lê o MPD aberto e busca os segmentos na origem.
      // Muitos MPDs brasileiros usam Widevine (cbcs/pssh) — sem CDM/licença não
      // tocam em player nenhum, nem no mpv; a mensagem de erro avisa.
      const dashFail = () => finalError(
        'DASH falhou no player embutido. Se o MPD usa DRM (Widevine/cbcs), não há como reproduzir sem licença — nem o mpv toca esses.',
        'dash',
      )
      const drmFail = () => finalError(
        'Canal protegido por DRM (Widevine): o Electron não embarca CDM e não há licença. Nenhum player local reproduz.',
        'drm',
      )
      // As chaves fornecidas pelo catálogo só são aplicadas pelo dash.js.
      // O proxy reescreve HLS, mas não os segmentos de um MPD. Para
      // DASH aberto restrito, o servidor precisa ler a lista inteira.
      if (!isElectron() && (privateHeaders || forceProxy() || (location.protocol === 'https:' && /^http:/i.test(url)))) {
        if (Object.keys(channel.clear_keys ?? {}).length) dashFail()
        else tryNormalizedHls()
        return
      }
      omitMediaReferrer()
      tryDash(url, drm => {
        if (drm) drmFail()
        else if (Object.keys(channel.clear_keys ?? {}).length) tryDash(proxied, dashFail)
        else if (isElectron()) desktopFallback()
        else tryNormalizedHls()
      })
    } else if (effectiveKind === 'hls' && negotiatedFrom) {
      // HLS negociado: se o manifesto da origem falhar, volta ao TS original.
      const original = negotiatedFrom
      playHls(() => {
        setConnectionNote(prev => `${prev} · HLS falhou, voltando ao MPEG-TS`)
        playMpegTs(original)
      })
    } else if (effectiveKind === 'hls' && isServerStream(url)) {
      // ADD-21: a conversão e o relay não aceitam endereço do próprio servidor.
      if (preferNativeHls) playNative(finalError, 25000)
      else void tryHls(url, finalError)
    } else if (effectiveKind === 'hls') {
      if (isElectron()) {
        // Desktop: hls.js via MSE é estável no Chromium e toca a maioria dos
        // streams direto. Fallbacks para codecs/containers exóticos.
        tryHls(proxied, () => tryMpegTs(hlsTsProxyUrl(url, playbackContext), desktopFallback), desktopFallback)
      } else {
        // Chrome pode consumir HLS genuíno da origem sem passar pelo FFmpeg.
        // Safari sem MSE preserva a normalização e o fallback nativo existentes.
        if (preferNativeHls) {
          // O player da Apple toca HEVC em MPEG-TS só com o áudio e não acusa
          // erro. O manifesto, ou o primeiro segmento quando o manifesto não
          // declara codec, diz antes; o servidor então copia o HEVC para fMP4
          // `hvc1`, que o iPhone decodifica.
          const showsVideo = direct(url, 'native')
            ? await appleNativeShowsVideo(url, 4000, proxied)
            : await appleNativeShowsVideo(proxied)
          if (!stillCurrent()) return
          if (showsVideo) {
            playNative(() => tryHls(proxied, tryNormalizedHls), 12000, () => {
              setConnectionNote(prev => `${prev} · sem imagem no player nativo`)
              tryNormalizedHls()
            })
          } else {
            setConnectionNote(prev => `${prev} · vídeo fora do formato da Apple`)
            tryNormalizedHls()
          }
        } else {
          playHls(tryNormalizedHls)
        }
      }
    } else if (effectiveKind === 'mpegts') {
      playMpegTs(url)
    } else if (effectiveKind === 'progressive') {
      // ADD-08: stream do próprio servidor (torrent) toca direto também no
      // navegador; o transcode só aceita origens do catálogo.
      if (isServerStream(url) || hasAnySuffix(url, ['.webm'])) {
        // Vídeo progressivo (MP4, WebM): o player nativo do Chromium lê direto.
        playNative(finalError)
      } else if (isElectron()) {
        // O Chromium aceita Matroska com AC-3 mas descarta o áudio sem erro.
        if (hasAnySuffix(url, ['.mkv'])) desktopFallback()
        else {
          if (isVod) offerVodAudio()
          tryNative(proxied, desktopFallback, 10000, 0, desktopFallback)
        }
      } else if (!preferNativeHls && !/Version\/.*Safari/i.test(navigator.userAgent) && hasAnySuffix(url, ['.mp4', '.m4v']) && direct(url, 'native')) {
        if (isVod) offerVodAudio()
        tryNative(url, () => { void playConverted() }, 10000, 0, undefined, proxied)
      } else {
        // Safari abre 5–10 Range paralelos por arquivo; na origem Xtream a
        // rajada estoura o timeout e leva o Cloudflare da CDN a bloquear o
        // host. O backend lê em uma conexão só e entrega HLS completo.
        await playConverted()
      }
    } else {
      // Kind desconhecido (URL sem extensão): IPTV costuma ser MPEG-TS ou HLS.
      if (isElectron()) {
        tryMpegTs(proxied, () => tryHls(proxied, () => tryNative(proxied, finalError)))
      } else {
        // Safari: transcode resolve qualquer formato (HLS, MPEG-TS, exótico).
        tryNormalizedHls()
      }
    }
  }, [clientId, channel.url, channel.id, channel.source, channel.headers, channel.clear_keys, channel.temporary, channel.debrid, channel.resolver, variants, onPlay, destroyPlayers, mpvAvailable, onSwitchMode, isVod, closeWatch])

  // Trocar de canal (outro grupo de variantes) zera o histórico de tentativas;
  // alternar entre fontes do mesmo grupo preserva.
  const variantGroupKey = variants?.map(v => v.id).join('|') ?? ''
  useEffect(() => {
    triedSourcesRef.current = new Set()
  }, [variantGroupKey])
  useEffect(() => { reloadRef.current = jump => { void loadInline(false, jump) } }, [loadInline])
  // Outro canal ou título é outra tentativa; a troca de fonte do mesmo grupo
  // não é. Canal sem variantes tem grupo vazio: o id dele marca a troca.
  const attemptKey = variantGroupKey || channel.id
  useEffect(() => {
    attemptRef.current = { start: performance.now(), reported: false }
    liveSessionRef.current = new LiveSession()
    // Fechar o player ou a página também termina a sessão.
    const unregister = beforePageHide(closeWatch)
    const unregisterEngine = beforePageHide(() => releaseEngine(true))
    return () => {
      unregister()
      unregisterEngine()
      closeWatch()
    }
  }, [attemptKey, closeWatch, releaseEngine])
  useEffect(() => {
    const loading = status === 'loading' || status === 'probing'
    const waiting = loading ? !gestureLoadRef.current : status === 'playing' && !paused && buffering && !seekWaitRef.current
    const running = status === 'playing' && !paused && !buffering
    // A conta começa quando a imagem anda: o Safari mostra o primeiro quadro e
    // pode levar segundos parado, o que ainda é abertura.
    if (running) watchRef.current.meter.start()
    watchRef.current.meter.set(waiting ? 'stalled' : running ? 'playing' : 'idle')
  }, [status, paused, buffering])

  const openMpv = useCallback(async () => {
    const seq = ++loadSeqRef.current
    destroyPlayers()
    setStatus('mpv')
    setErrorMsg('')
    setConnectionNote('Entregando stream para o mpv...')
    const viaEngine = channel.resolver?.kind === 'acestream'
    const request = new AbortController()
    loadCleanupRef.current.push(() => request.abort())
    let release = () => {}
    if (viaEngine) releaseServerMpv()
    try {
      const url = channel.temporary
        ? await renewTemporaryUrl(channel.temporary, new AbortController().signal).catch(() => channel.url)
        // Sem o debrid, a URL só existe com o motor de torrent ligado.
        : channel.debrid || channel.resolver
          ? await askLink(channel, request.signal).then(link => link.url, error => {
            if (channel.url) return channel.url
            throw error
          })
          : channel.url
      if (viaEngine) release = holdForMpv(url)
      if (seq !== loadSeqRef.current) {
        release()
        return
      }
      if (window.electron) {
        const result = await window.electron.mpvPlay(url, channel.title, channel.headers, !isVod)
        if (!result.ok) throw new Error(result.error || 'mpv não retornou sucesso')
        setConnectionNote('mpv abriu em uma janela externa')
      } else {
        // Modo web (iPad na LAN): o backend abre o mpv na máquina do servidor.
        await apiPlay(url, channel.title, !isVod)
        setConnectionNote('mpv abriu no desktop que roda o servidor')
      }
    } catch (err) {
      release()
      if (seq !== loadSeqRef.current) return
      const msg = err instanceof Error ? err.message : String(err)
      setStatus('error')
      setConnectionNote('mpv falhou')
      setErrorMsg(`Não foi possível abrir no mpv: ${msg}`)
    }
  }, [channel, destroyPlayers, isVod])

  useEffect(() => {
    prevActiveRef.current = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null
  }, [channel.id])

  useEffect(() => {
    const cancel = deferEffect(() => (mode === 'mpv' ? openMpv() : loadInline()))
    return () => {
      cancel()
      loadSeqRef.current += 1
      pauseWatchRef.current()
      destroyPlayers(false)
    }
  }, [mode, channel.id, loadInline, openMpv, destroyPlayers])

  useEffect(() => {
    return () => {
      prevActiveRef.current?.focus()
    }
  }, [])

  useEffect(() => {
    // Move focus into the dialog so Tab trapping works reliably.
    containerRef.current?.focus()
  }, [])

  useEffect(() => {
    if (status !== 'error') return
    let cancelled = false
    fetchChannels({ q: channel.title, limit: 10 }).then(res => {
      if (!cancelled && res.ok) {
        setAltSources({
          channelId: channel.id,
          list: res.channels.filter(c => c.id !== channel.id && c.title.toLowerCase() === channel.title.toLowerCase()).slice(0, 4),
        })
      }
    }).catch(() => {})
    return () => { cancelled = true }
  }, [status, channel.title, channel.id])

  // Resolução real (o selo da playlist às vezes diz SD num stream 720p).
  useEffect(() => {
    const video = videoRef.current
    if (!video) return
    setVideoHeight(0)
    const onResize = () => setVideoHeight(video.videoHeight || 0)
    video.addEventListener('loadedmetadata', onResize)
    video.addEventListener('resize', onResize)
    return () => {
      video.removeEventListener('loadedmetadata', onResize)
      video.removeEventListener('resize', onResize)
    }
  }, [channel.id, mode])

  // Continuar assistindo: retoma filmes/episódios e grava a posição.
  // Título de addon: a chave é do título (`addon:tipo:id`), não do stream.
  const progressKey = channel.progress_key ?? channel.id
  useRemoteProgress(videoRef, playingUrlRef, `${mode}|${channel.id}`)
  const resumeAt = isVod ? vodProgressFor(progressKey)?.position : undefined
  useEffect(() => {
    const video = videoRef.current
    if (!video || !isVod) return
    initialResume.current = resumeAt ?? 0
    let resumed = false
    const resume = () => {
      if (vodWindow.current?.total || resumed || !resumeAt || !Number.isFinite(video.duration) || resumeAt >= video.duration - 5) return
      resumed = true
      video.currentTime = resumeAt
    }
    const entry = progressEntry(channel)
    const point = () => {
      const windowInfo = vodWindow.current
      const duration = windowInfo?.total || video.duration
      if (!Number.isFinite(duration) || duration <= 0 || video.currentTime <= 0) return null
      return { position: video.currentTime + (windowInfo?.offset ?? 0), duration }
    }
    const save = () => {
      const now = point()
      if (now) saveVodProgress(entry, now.position, now.duration)
    }
    // ADD-11: o intervalo grava no aparelho e o servidor recebe em ritmo menor;
    // pausar, sair do player e fechar a página mandam na hora.
    const saveNow = () => { save(); flushVodProgress?.() }
    const scrobbler = createScrobbler(entry, point)
    const onPlaying = () => scrobbler.notify('start')
    const onPause = () => { saveNow(); scrobbler.notify('pause') }
    const onHidden = () => { if (document.visibilityState === 'hidden') saveNow() }
    const onLeave = () => { saveNow(); scrobbler.close() }
    video.addEventListener('loadedmetadata', resume)
    video.addEventListener('playing', onPlaying)
    video.addEventListener('pause', onPause)
    document.addEventListener('visibilitychange', onHidden)
    window.addEventListener('pagehide', onLeave)
    const timer = window.setInterval(() => { if (!video.paused) save() }, VOD_PROGRESS_INTERVAL_MS)
    return () => {
      onLeave()
      window.clearInterval(timer)
      video.removeEventListener('loadedmetadata', resume)
      video.removeEventListener('playing', onPlaying)
      video.removeEventListener('pause', onPause)
      document.removeEventListener('visibilitychange', onHidden)
      window.removeEventListener('pagehide', onLeave)
    }
    // A posição salva só importa ao abrir o título; regravá-la não reinicia.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [channel.id, isVod, mode])

  // PiP: API padrão (Chromium, iPad, Mac) ou modo de apresentação do WebKit
  // (iPhone). `autopictureinpicture` faz o iOS entrar em PiP sozinho ao sair
  // do app com o vídeo tocando.
  const [pipSupported, setPipSupported] = useState(false)
  useEffect(() => {
    const video = videoRef.current
    if (!video) return
    video.setAttribute('autopictureinpicture', '')
    video.setAttribute('x-webkit-airplay', 'allow')
    setPipSupported(presentation.pipAvailable(video))
    const sync = () => setPictureInPicture(presentation.inPictureInPicture(video))
    for (const event of presentation.PIP_EVENTS) video.addEventListener(event, sync)
    return () => {
      for (const event of presentation.PIP_EVENTS) video.removeEventListener(event, sync)
    }
  }, [mode])

  const togglePictureInPicture = useCallback(() => {
    presentation.togglePictureInPicture(videoRef.current)
  }, [])

  const handleVolume = useCallback((v: number) => {
    const video = videoRef.current
    setVolume(v)
    try { localStorage.setItem('iptv_volume', String(v)) } catch { /* ignore */ }
    if (!video) return
    video.volume = v
    if (v > 0 && video.muted) {
      video.muted = false
      setMuted(false)
      try { localStorage.setItem('iptv_muted', '0') } catch { /* ignore */ }
    }
  }, [])

  const toggleMute = useCallback(() => {
    const v = videoRef.current
    if (!v) return
    v.muted = !v.muted
    setMuted(v.muted)
    try { localStorage.setItem('iptv_muted', v.muted ? '1' : '0') } catch { /* ignore */ }
  }, [])

  const togglePlay = useCallback(() => {
    const v = videoRef.current
    if (!v) return
    if (v.paused) void v.play().catch(() => {})
    else v.pause()
  }, [])

  // Sincroniza estado pausado e timeline com o elemento de vídeo.
  useEffect(() => {
    const v = videoRef.current
    if (!v) return
    setPlaybackPosition(0)
    setPlaybackDuration(0)
    // O Safari dispara `loadeddata` com o primeiro quadro e pode levar segundos
    // até andar. `waiting` e `playing` dizem se a imagem anda de fato; a espera
    // curta de um salto não chega a mostrar o aviso.
    let waitTimer: number | undefined
    let waitedAt = 0
    const endWait = () => { window.clearTimeout(waitTimer); setBuffering(false) }
    const onWaiting = () => {
      waitedAt = v.currentTime
      seekWaitRef.current = v.seeking
      window.clearTimeout(waitTimer)
      waitTimer = window.setTimeout(() => setBuffering(true), BUFFERING_NOTICE_MS)
    }
    const onPause = () => { setPaused(true); endWait() }
    const onPlaying = () => { setPaused(false); endWait() }
    const syncTimeline = () => {
      if (v.currentTime > waitedAt + 0.1 && !v.seeking) endWait()
      const offset = vodWindow.current?.offset ?? 0
      setPlaybackPosition(offset + (Number.isFinite(v.currentTime) ? v.currentTime : 0))
      setPlaybackDuration(vodWindow.current?.total || (Number.isFinite(v.duration) && v.duration > 0 ? offset + v.duration : 0))
    }
    setBuffering(false)
    v.addEventListener('waiting', onWaiting)
    v.addEventListener('pause', onPause)
    v.addEventListener('playing', onPlaying)
    v.addEventListener('timeupdate', syncTimeline)
    v.addEventListener('durationchange', syncTimeline)
    v.addEventListener('loadedmetadata', syncTimeline)
    return () => {
      window.clearTimeout(waitTimer)
      v.removeEventListener('waiting', onWaiting)
      v.removeEventListener('pause', onPause)
      v.removeEventListener('playing', onPlaying)
      v.removeEventListener('timeupdate', syncTimeline)
      v.removeEventListener('durationchange', syncTimeline)
      v.removeEventListener('loadedmetadata', syncTimeline)
    }
  }, [channel.id, mode])

  const handleSeek = useCallback((seconds: number) => {
    const video = videoRef.current
    if (!video || !Number.isFinite(seconds)) return
    const time = Math.max(0, Math.min(seconds, playbackDuration || video.duration || seconds))
    const info = vodWindow.current
    const local = time - (info?.offset ?? 0)
    if (info && !inSeekableRange(video.seekable, local)) {
      // A saída MP4 do Electron é sequencial. HLS EVENT só conhece o trecho
      // convertido até aqui. Reabra a origem no ponto absoluto solicitado.
      void loadInline(false, { offset: time, total: playbackDuration })
    } else {
      video.currentTime = local
    }
    setPlaybackPosition(time)
  }, [playbackDuration, loadInline])

  useEffect(() => {
    const v = videoRef.current
    if (!v) return
    // Apply persisted volume/mute on each new channel
    v.volume = volume
    v.muted = muted
    const onVol = () => {
      // Volume zero posto pelo player com a janela oculta: para quem assiste, segue mudo.
      if (restoreSoundRef.current && !v.volume) return
      setMuted(v.muted)
      setVolume(v.volume)
    }
    v.addEventListener('volumechange', onVol)
    return () => {
      v.removeEventListener('volumechange', onVol)
      // A troca vale só para este canal: o próximo começa com o som escolhido.
      restoreSoundRef.current?.()
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [channel.id])

  const toggleFullscreen = useCallback(() => {
    presentation.toggleFullscreen(containerRef.current, videoRef.current, { preferNative: isAppleMobile() })
  }, [])

  // Toque: o primeiro toque no vídeo mostra/esconde os controles (como nos
  // apps de vídeo); pausar fica no botão. Com mouse o clique alterna o play.
  const touchUi = useMediaQuery('(hover: none)')
  const seekBy = useCallback((delta: number) => {
    const video = videoRef.current
    if (!video || (!vodWindow.current?.total && !Number.isFinite(video.duration))) return
    handleSeek(video.currentTime + (vodWindow.current?.offset ?? 0) + delta)
    revealControls()
  }, [handleSeek, revealControls])
  const lastTapRef = useRef({ at: 0, side: 0 })
  const onVideoClick = useCallback((event: { clientX: number; currentTarget: HTMLVideoElement }) => {
    if (dock) { onToggleMinimize?.(); return }
    if (!touchUi) { togglePlay(); return }
    // Dois toques seguidos no mesmo lado pulam 10 s num filme (esquerda volta).
    const rect = event.currentTarget.getBoundingClientRect()
    const side = event.clientX - rect.left < rect.width / 2 ? -1 : 1
    const now = performance.now()
    const double = now - lastTapRef.current.at < DOUBLE_TAP_MS && lastTapRef.current.side === side
    lastTapRef.current = { at: double ? 0 : now, side }
    if (double && isVod && playbackDuration > 0) { seekBy(side * SEEK_STEP_SECONDS); return }
    if (controlsVisible && !keepControls) setControlsVisible(false)
    else revealControls()
  }, [controlsVisible, dock, isVod, keepControls, onToggleMinimize, playbackDuration, revealControls, seekBy, togglePlay, touchUi])

  // Deslizar na vertical sobre o vídeo troca de canal no ao vivo: para cima
  // vai ao próximo, como nos botões. Movimento curto, lento ou inclinado não conta.
  const swipeRef = useRef<{ x: number; y: number; at: number } | null>(null)
  const swipeZap = Boolean(onZap) && !isVod && touchUi
  const onVideoTouchStart = useCallback((event: { touches: ArrayLike<{ clientX: number; clientY: number }> }) => {
    const touch = event.touches[0]
    swipeRef.current = event.touches.length === 1 ? { x: touch.clientX, y: touch.clientY, at: performance.now() } : null
  }, [])
  const onVideoTouchEnd = useCallback((event: { changedTouches: ArrayLike<{ clientX: number; clientY: number }> }) => {
    const from = swipeRef.current
    const touch = event.changedTouches[0]
    swipeRef.current = null
    if (!from || !touch || !swipeZap || !onZap) return
    const dx = touch.clientX - from.x
    const dy = touch.clientY - from.y
    if (Math.abs(dy) < SWIPE_MIN_PX || Math.abs(dy) < 2 * Math.abs(dx) || performance.now() - from.at > SWIPE_MAX_MS) return
    onZap(dy < 0 ? 1 : -1)
  }, [onZap, swipeZap])

  const handleClose = useCallback(() => {
    if (document.fullscreenElement) {
      void document.exitFullscreen().catch(() => {})
    }
    onClose()
  }, [onClose])

  useEffect(() => {
    const onFsChange = () => setFullscreen(Boolean(document.fullscreenElement))
    document.addEventListener('fullscreenchange', onFsChange)
    return () => document.removeEventListener('fullscreenchange', onFsChange)
  }, [])

  usePlayerKeyboard({
    mode, videoRef, drawerOpen, setDrawerOpen, showShortcuts, setShowShortcuts,
    volume, handleVolume, toggleMute, toggleFullscreen, handleClose, seekBy,
    minimized, onZap, onLastChannel,
  })

  // Ao recolher para o mini-player, sai da tela cheia e fecha a gaveta.
  const [wasMinimized, setWasMinimized] = useState(minimized)
  if (wasMinimized !== minimized) {
    setWasMinimized(minimized)
    if (minimized) {
      setDrawerOpen(false)
      setShowShortcuts(false)
    }
  }
  useEffect(() => {
    if (minimized && document.fullscreenElement) void document.exitFullscreen().catch(() => {})
  }, [minimized])

  useEffect(() => {
    return () => {
      if (document.fullscreenElement) {
        void document.exitFullscreen().catch(() => {})
      }
    }
  }, [])

  // Canais vizinhos: os próximos da lista que abriu o player, dando a volta.
  const currentNeighbour = (neighbours ?? []).findIndex(group =>
    group.key === channel.id || group.variants.some(variant => variant.id === channel.id))
  const nearby = (neighbours ?? [])
    .map((_group, index, all) => all[(index + currentNeighbour + 1) % all.length])
    .filter((group, index, all) => all.indexOf(group) === index
      && group.key !== channel.id && !group.variants.some(variant => variant.id === channel.id))
    .slice(0, NEIGHBOUR_LIMIT)
  const playNeighbour = (group: ChannelGroup) => {
    const named = (variant: ChannelVariant): ChannelVariant => ({ ...variant, card_name: group.display_name })
    onPlay(named(group.primary), 'inline', group.variant_count > 1 ? group.variants.map(named) : undefined)
  }

  // Informações do canal: na gaveta lateral, ou abaixo do vídeo no celular em pé.
  const infoTabIndex = stage || drawerOpen ? 0 : -1
  const channelInfo = (
    <>
    {guide && (guide.now || guide.next) && (
      <div className="mb-4 space-y-2 rounded-2xl border border-emerald-400/15 bg-emerald-500/[0.06] p-3 text-sm">
        {guide.now && (
          <div>
            <div className="text-[10px] font-black uppercase tracking-[0.18em] text-emerald-300">
              Agora · {formatClock(guide.now.start)}–{formatClock(guide.now.stop)}
            </div>
            <div className="font-bold text-white">{guide.now.title}</div>
            {guide.now.description && <p className="mt-1 text-xs leading-relaxed text-ink-300">{guide.now.description}</p>}
          </div>
        )}
        {guide.next && (
          <div className="text-xs text-ink-300">
            <span className="font-black uppercase tracking-[0.14em] text-ink-400">A seguir · {formatClock(guide.next.start)}</span>{' '}
            {guide.next.title}
          </div>
        )}
      </div>
    )}
    <div className="mb-4 flex flex-wrap gap-2 text-xs text-ink-400">
      {channel.group && (
        <span
          className="rounded-full border border-white/10 px-2.5 py-1"
          title={channel.group_raw && channel.group_raw !== channel.group ? `Grupo da fonte: ${channel.group_raw}` : undefined}
        >
          {/* Sem `genre`: o pipeline não emite `iptv-genre` de propósito —
              o rótulo canônico de group-title já codifica o gênero. */}
          {channel.group}
        </span>
      )}
      {channel.source && <span className="rounded-full border border-white/10 px-2.5 py-1 font-mono" title={channel.source}>{friendlySourceName(channel.source)}</span>}
    </div>

    {variants && variants.length > 1 && (
      <div className="mb-5 rounded-2xl border border-white/10 bg-black/20 p-3">
        <div className="mb-2 text-[10px] font-black uppercase tracking-[0.18em] text-ink-500">
          Fontes & qualidade
        </div>
        <div className={`grid grid-cols-[minmax(0,1fr)] gap-1.5 ${stage ? '' : 'max-h-56 overflow-y-auto pr-1'}`}>
          {variants.map((v, index) => {
            const current = v.id === channel.id
            return (
              <button
                key={v.id}
                onClick={() => { if (!current) onPlay(v, 'inline', variants) }}
                aria-current={current ? 'true' : undefined}
                tabIndex={infoTabIndex}
                title={variantLabels[index]}
                className={`flex min-w-0 items-center gap-2 rounded-lg border px-2.5 py-2 text-left transition focus:outline-none focus:ring-2 focus:ring-violet-500/40 ${
                  current
                    ? 'border-emerald-400/40 bg-emerald-500/10'
                    : 'border-white/[0.06] bg-white/[0.02] hover:border-violet-400/40 hover:bg-violet-500/10'
                }`}
              >
                <QualityBadge quality={v.quality} />
                <span className="min-w-0 flex-1 truncate text-[11px] font-mono text-ink-300">
                  {variantLabels[index]}
                  {/* HUB-09: a fonte que toca mostra a resolução real do vídeo. */}
                  {current && resolution ? ` · ${resolution}` : ''}
                </span>
                {current
                  ? <span className="text-[10px] font-black text-emerald-300">ATUAL</span>
                  : <ChevronRight size={14} className="text-violet-300" />}
              </button>
            )
          })}
        </div>
      </div>
    )}

    {status === 'playing' && hlsLevels.length > 0 && (
      <div className="mb-3 rounded-xl border border-white/10 bg-black/20 p-2 text-xs text-ink-400">
        <span className="font-bold text-ink-300">Qualidade: </span>
        {hlsCurrentLevel === -1 ? 'Auto' : hlsLevels[hlsCurrentLevel]?.height > 0
          ? `${hlsLevels[hlsCurrentLevel].height}p`
          : 'Manual'}
        {currentBitrate > 0 && <span className="ml-2 font-mono text-ink-500">
          {currentBitrate >= 1_000_000
            ? `${(currentBitrate / 1_000_000).toFixed(1)} Mbps`
            : `${Math.round(currentBitrate / 1000)} kbps`}
        </span>}
      </div>
    )}

    <div className="mb-5 rounded-2xl border border-white/10 bg-black/20 p-3">
      {isAppleMobile() && presentation.iosStandalone() && (
        <p className="mb-3 text-xs leading-relaxed text-ink-400">
          Picture-in-Picture não funciona no app da Tela de Início (limitação do iOS). Abra o endereço numa aba do Safari para usar a janela flutuante.
        </p>
      )}
      <div className="mb-1 text-[10px] font-black uppercase tracking-[0.18em] text-ink-500">Conexão</div>
      <div className="text-sm leading-relaxed text-ink-300">{connectionNote || kindLabel(streamKind)}</div>
    </div>

    <div className={`grid gap-2 ${stage ? '' : 'mt-auto'}`}>
      <button onClick={() => void loadInline(true)} className="btn-violet justify-center text-sm" tabIndex={infoTabIndex}>
        {status === 'playing' ? 'Recarregar stream' : status === 'error' ? 'Tentar novamente' : 'Testar no player interno'}
      </button>
      {mpvAvailable && (
        <button onClick={() => onSwitchMode('mpv')} className="btn-ghost justify-center text-sm" tabIndex={infoTabIndex}>
          Abrir no mpv
        </button>
      )}
      {status === 'error' && (
        <p className="pt-2 text-xs leading-relaxed text-ink-500">
          A conexão, o formato ou o player pode estar instável. Tente outra fonte.
        </p>
      )}
    </div>
    {nearby.length > 0 && (
      <section aria-label="Outros canais" className="mt-4 border-t border-white/10 pt-4">
        <h3 className="mb-2 text-[10px] font-black uppercase tracking-[0.18em] text-ink-400">Outros canais</h3>
        <div className="-mx-1 flex snap-x gap-2 overflow-x-auto px-1 pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {nearby.map(group => (
            <button
              key={group.key}
              type="button"
              tabIndex={infoTabIndex}
              onClick={() => playNeighbour(group)}
              aria-label={`Assistir ${displayTitle(group.display_name)}`}
              className="flex w-24 flex-shrink-0 snap-start flex-col items-center gap-1.5 rounded-xl border border-white/[0.08] bg-white/[0.03] p-2 text-center transition hover:border-violet-400/40 hover:bg-violet-500/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/50"
            >
              <span className="block h-12 w-full overflow-hidden rounded-lg bg-bg-elevated">
                <ChannelLogo channel={group.primary} className="h-full w-full" size="sm" />
              </span>
              <span className="line-clamp-2 min-h-[2lh] text-[11px] font-bold leading-tight text-ink-200">{displayTitle(group.display_name)}</span>
              <CountryBadge country={group.country} />
            </button>
          ))}
        </div>
      </section>
    )}
    </>
  )

  return (
    <div
      id="player-container"
      ref={containerRef}
      role="dialog"
      aria-modal={minimized ? undefined : 'true'}
      aria-label={`Player — ${title}`}
      tabIndex={-1}
      aria-busy={status === 'probing' || status === 'loading'}
      data-minimized={minimized ? 'true' : undefined}
      data-dock={dock ? 'true' : undefined}
      className={dock
        ? 'fixed inset-x-2 bottom-[calc(max(var(--tabbar-height),var(--safe-bottom))+0.5rem)] z-40 flex h-16 overflow-hidden rounded-2xl border border-white/15 bg-[#0B0B12] text-ink-100 shadow-[0_12px_40px_rgba(0,0,0,0.6)] animate-fade-in'
        : minimized
        ? 'fixed bottom-[calc(max(var(--tabbar-height),var(--safe-bottom))+0.75rem)] right-[calc(var(--safe-right)+0.75rem)] z-50 flex aspect-video w-[min(calc(100vw-1.5rem),400px)] overflow-hidden rounded-2xl border border-white/15 bg-black text-ink-100 shadow-[0_24px_70px_rgba(0,0,0,0.6)] animate-fade-in'
        : `pt-safe pb-safe px-safe fixed inset-0 z-50 flex bg-[#050508]/98 text-ink-100 animate-fade-in ${stage ? 'flex-col' : ''}`}
      data-layout={stage ? 'stage' : undefined}
      onKeyDown={(e) => {
        if (e.key !== 'Tab' || minimized) return
        const root = containerRef.current
        if (!root) return

        const focusables = getFocusableElements(root)
        if (focusables.length === 0) {
          e.preventDefault()
          root.focus()
          return
        }

        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        const active = document.activeElement instanceof HTMLElement ? document.activeElement : null

        if (!active || !root.contains(active)) {
          e.preventDefault()
          ;(e.shiftKey ? last : first).focus()
          return
        }

        if (e.shiftKey) {
          if (active === first || active === root) {
            e.preventDefault()
            last.focus()
          }
        } else {
          if (active === last) {
            e.preventDefault()
            first.focus()
          }
        }
      }}
    >
      {/* Drawer flutuante (esquerda) — info do canal + fontes. Some por padrão. */}
      {drawerShown && !minimized && (
        <button
          onClick={() => setDrawerOpen(false)}
          aria-label="Fechar painel"
          className="absolute inset-0 z-30 bg-black/40 backdrop-blur-[2px] animate-fade-in"
        />
      )}
      {/* `*:shrink-0`: numa coluna flex com rolagem, o título (line-clamp) e a
          capa quadrada encolhiam para caber na altura e apareciam cortados. */}
      <aside
        className={`absolute bottom-[var(--safe-bottom)] left-[var(--safe-left)] top-[var(--safe-top)] z-40 flex w-[min(88vw,360px)] flex-col overflow-y-auto *:shrink-0 border-r border-white/10 bg-bg-surface/95 p-4 shadow-card backdrop-blur-2xl transition-transform duration-200 sm:p-5 ${
          drawerShown ? 'translate-x-0' : '-translate-x-[calc(100%+var(--safe-left))]'
        }`}
        aria-hidden={!drawerShown}
        hidden={minimized || stage}
      >
        <div className="mb-5 flex items-center justify-between">
          <StatusPill status={status} vod={isVod} waiting={buffering} />
          <button
            onClick={() => setDrawerOpen(false)}
            className="flex h-11 w-11 items-center justify-center rounded-xl border border-white/10 text-ink-400 transition hover:border-white/25 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            aria-label="Fechar painel"
            tabIndex={drawerOpen ? 0 : -1}
          >
            <X size={18} />
          </button>
        </div>

        <div className="relative mb-5 aspect-square overflow-hidden rounded-3xl border border-white/10 bg-bg-elevated shadow-card">
          <ChannelLogo channel={channel} className="h-full w-full" size="lg" />
          <div className="absolute inset-0 bg-gradient-to-t from-black/70 via-transparent to-transparent" />
          <div className="absolute bottom-3 left-3 right-3 flex items-center gap-2">
            {resolution
              ? <span className="quality-badge border-violet-300/40 bg-violet-500/20 text-violet-100" title="Resolução real do vídeo">{resolution}</span>
              : <QualityBadge quality={channel.quality} />}
            <span className="min-w-0 truncate rounded-md border border-white/10 bg-black/40 px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-ink-300">
              {kindLabel(streamKind)}
            </span>
          </div>
        </div>

        <h2 className="mb-2 text-2xl font-black leading-tight tracking-tight text-white line-clamp-2">{title}</h2>
        {channelInfo}
      </aside>

      {/* Área de vídeo — ocupa toda a tela */}
      <main
        className={`relative overflow-hidden bg-black ${dock ? 'w-28 flex-none' : stage ? 'aspect-video w-full flex-none' : 'flex-1'} ${controlsVisible || keepControls ? '' : 'cursor-none'}`}
        onMouseMove={revealControls}
      >
        {!dock && (<>
        {/* Barra superior flutuante (auto-hide): hambúrguer + título + fechar */}
        <div className={`pointer-events-none absolute inset-x-0 top-0 z-20 flex items-center gap-3 bg-gradient-to-b from-black/80 to-transparent ${minimized ? 'px-2 py-2' : 'px-[var(--page-pad)] py-3'} transition-[opacity,visibility] duration-300 ${
          // `invisible`: com opacidade 0 os botões seguiam recebendo o toque e
          // um toque no canto do vídeo fechava o player.
          controlsVisible || keepControls ? 'opacity-100' : 'invisible opacity-0'
        }`}>
          {!minimized && !stage && (
            <button
              onClick={() => setDrawerOpen(o => !o)}
              aria-label="Abrir/fechar painel do canal"
              aria-expanded={drawerOpen}
              className="pointer-events-auto flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-xl border border-white/15 bg-black/40 text-white backdrop-blur-md transition hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            >
              <Menu size={20} />
            </button>
          )}
          {/* No celular em pé o título fica no painel abaixo do vídeo. */}
          <div className="min-w-0 flex-1">
            {!stage && (
              <>
                <div className="truncate text-sm font-black text-white drop-shadow">{title}</div>
                <div className="truncate text-[11px] text-ink-300">{headerSubtitle}</div>
              </>
            )}
          </div>
          {onToggleMinimize && (
            <button
              onClick={onToggleMinimize}
              aria-label={minimized ? 'Expandir player' : 'Minimizar player'}
              title={minimized ? 'Expandir player' : 'Minimizar e continuar navegando'}
              className="pointer-events-auto flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-xl border border-white/15 bg-black/40 text-white backdrop-blur-md transition hover:border-white/30 hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
            >
              {minimized ? <Maximize2 size={17} /> : <Minimize2 size={17} />}
            </button>
          )}
          <button
            onClick={handleClose}
            aria-label="Fechar player"
            className="pointer-events-auto flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-xl border border-white/15 bg-black/40 text-white backdrop-blur-md transition hover:border-white/30 hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
          >
            <X size={18} />
          </button>
        </div>
        </>)}

        {autoplayMuted && muted && mode === 'inline' && !dock && (
          <div className="pointer-events-none absolute inset-x-0 top-[72px] z-30 flex justify-center px-[var(--page-pad)]">
            <button
              onClick={() => {
                const video = videoRef.current
                if (video) video.muted = false
                setMuted(false)
                setAutoplayMuted(false)
                try { localStorage.setItem('iptv_muted', '0') } catch { /* ignore */ }
              }}
              className="pointer-events-auto flex min-h-11 items-center gap-2 rounded-full border border-white/20 bg-black/70 px-4 text-sm font-black text-white shadow-card backdrop-blur-md"
            >
              <VolumeX size={16} aria-hidden="true" /> Ativar som
            </button>
          </div>
        )}

        {streamNote && !minimized && (
          <div className="pointer-events-none absolute inset-x-0 top-[68px] z-20 flex justify-center px-[var(--page-pad)]">
            <div className="pointer-events-auto flex max-w-xl items-center gap-2 rounded-xl border border-amber-400/30 bg-amber-500/15 px-3 py-1.5 text-xs text-amber-100 backdrop-blur-md">
              <span className="font-semibold">Stream degradado</span>
              <span className="text-amber-100/80">{streamNote}</span>
              <button
                onClick={() => { streamNoteDismissedRef.current = true; setStreamNote('') }}
                aria-label="Dispensar aviso de stream degradado"
                className="rounded p-0.5 text-amber-100/70 transition hover:bg-white/10 hover:text-amber-100"
              >
                <X size={13} />
              </button>
            </div>
          </div>
        )}

        <div className="absolute inset-0 overflow-hidden bg-black">
          {mode === 'mpv' ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-5 bg-[radial-gradient(circle_at_center,rgba(16,185,129,0.12),transparent_45%),#050508] px-6 text-center">
              <div className="h-24 w-24 overflow-hidden rounded-3xl border border-emerald-500/25 shadow-emerald">
                <ChannelLogo channel={channel} className="h-full w-full" size="lg" />
              </div>
              <div>
                <div className="mb-2 text-2xl font-black text-white">{title}</div>
                <div className="inline-flex items-center gap-2 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-3 py-1 text-sm text-emerald-300">
                  <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
                  {status === 'error' ? 'mpv não abriu' : 'Reproduzindo no mpv'}
                </div>
              </div>
              {status === 'error' && <p className="max-w-lg text-sm leading-relaxed text-ink-400">{errorMsg}</p>}
              <div className="flex flex-wrap justify-center gap-3">
                <button onClick={() => void openMpv()} className="btn-violet text-sm">Reabrir no mpv</button>
                <button onClick={() => onSwitchMode('inline')} className="btn-ghost text-sm">Voltar ao player interno</button>
              </div>
            </div>
          ) : (
            <>
              <video
                ref={videoRef}
                className="h-full w-full object-contain"
                controls={false}
                playsInline
                muted={muted}
                aria-label={`Vídeo — ${channel.title}`}
                onClick={onVideoClick}
                onTouchStart={onVideoTouchStart}
                onTouchEnd={onVideoTouchEnd}
                style={swipeZap ? { touchAction: 'none' } : undefined}
              />

              {status === 'playing' && buffering && !paused && (
                <div role="status" className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
                  <span className={`rounded-full border-2 border-violet-400 border-t-transparent animate-spin ${dock ? 'h-5 w-5' : 'h-20 w-20'}`} />
                  <span className="sr-only">Carregando vídeo</span>
                </div>
              )}

              {/* Toque: pausar e pular ficam no centro, ao alcance do polegar. */}
              {status === 'playing' && !minimized && touchUi && !paused && (
                <div className={`pointer-events-none absolute inset-0 z-10 flex items-center justify-center gap-6 transition-[opacity,visibility] duration-300 ${
                  controlsVisible || keepControls ? 'opacity-100' : 'invisible opacity-0'
                }`}>
                  {isVod && playbackDuration > 0 && (
                    <button onClick={() => seekBy(-SEEK_STEP_SECONDS)} aria-label="Voltar 10 segundos" className="pointer-events-auto flex h-12 w-12 items-center justify-center rounded-full border border-white/15 bg-black/50 text-white backdrop-blur-md">
                      <RotateCcw size={20} aria-hidden="true" />
                    </button>
                  )}
                  <button onClick={togglePlay} aria-label="Pausar" className="pointer-events-auto flex h-16 w-16 items-center justify-center rounded-full border border-white/20 bg-black/50 text-white backdrop-blur-md">
                    <Pause size={26} fill="currentColor" aria-hidden="true" />
                  </button>
                  {isVod && playbackDuration > 0 && (
                    <button onClick={() => seekBy(SEEK_STEP_SECONDS)} aria-label="Avançar 10 segundos" className="pointer-events-auto flex h-12 w-12 items-center justify-center rounded-full border border-white/15 bg-black/50 text-white backdrop-blur-md">
                      <RotateCw size={20} aria-hidden="true" />
                    </button>
                  )}
                </div>
              )}

              {/* Indicador central de pausa (clique no vídeo alterna play/pause) */}
              {status === 'playing' && paused && !dock && (
                <button
                  onClick={togglePlay}
                  aria-label="Continuar"
                  className="absolute inset-0 z-10 flex items-center justify-center bg-black/30 transition"
                >
                  <span className="flex h-20 w-20 items-center justify-center rounded-full border border-white/20 bg-black/50 text-white backdrop-blur-md">
                    <Play size={32} className="ml-1" fill="currentColor" />
                  </span>
                </button>
              )}

              {(status === 'probing' || status === 'loading') && (
                <div className={`absolute inset-0 flex items-center justify-center bg-[radial-gradient(circle_at_center,rgba(124,58,237,0.16),transparent_42%),rgba(5,5,8,0.94)] ${minimized || stage ? 'px-2' : 'px-6'}`}>
                  <div className={minimized || stage ? 'text-center' : 'max-w-md rounded-3xl border border-white/10 bg-bg-surface/85 p-6 text-center shadow-card backdrop-blur-xl'}>
                    <div className={`mx-auto flex items-center justify-center rounded-2xl border border-violet-500/25 bg-violet-500/10 ${dock ? 'h-9 w-9' : 'mb-4 h-14 w-14'}`}>
                      <div className={`rounded-full border-2 border-violet-400 border-t-transparent animate-spin ${dock ? 'h-4 w-4' : 'h-7 w-7'}`} />
                    </div>
                    <div className={`mb-1 text-lg font-black text-white ${dock ? 'sr-only' : ''}`}>
                      {debridPhase === 'asking' ? (channel.resolver?.kind === 'acestream' ? 'Abrindo no AceStream' : 'Pedindo ao debrid') : status === 'probing' ? 'Validando origem' : 'Abrindo stream'}
                    </div>
                    {!minimized && <p className="text-sm leading-relaxed text-ink-400">{connectionNote || 'Testando a fonte antes de conectar o player.'}</p>}
                    {debridPhase === 'asking' && !dock && (
                      <button type="button" onClick={() => cancelDebridRef.current()} className="btn-ghost mt-3 min-h-11 text-sm">Cancelar pedido</button>
                    )}
                  </div>
                </div>
              )}

              {status === 'error' && minimized && !dock && (
                <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/90 px-3 text-center">
                  <div className="text-sm font-black text-white">Fonte indisponível</div>
                  {onToggleMinimize && <button onClick={onToggleMinimize} className="btn-ghost text-xs">Ver opções</button>}
                </div>
              )}

              {status === 'error' && !minimized && (
                <div className="absolute inset-0 flex items-center justify-center bg-[radial-gradient(circle_at_center,rgba(239,68,68,0.10),transparent_45%),rgba(5,5,8,0.96)] px-6">
                  <div className="w-full max-w-xl rounded-3xl border border-red-500/20 bg-bg-surface/90 p-6 text-center shadow-card backdrop-blur-xl">
                    <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border border-red-500/25 bg-red-500/10 text-2xl">!</div>
                    <div className="mb-1 text-xl font-black text-white">{debridPhase === 'cancelled' ? 'Pedido cancelado' : 'Fonte indisponível'}</div>
                    <div className="mb-4 text-xs font-bold uppercase tracking-[0.22em] text-red-300/80">{connectionNote || kindLabel(streamKind)}</div>
                    <p className="mx-auto mb-5 max-w-lg text-sm leading-relaxed text-ink-400">{errorMsg}</p>
                    <div className="flex flex-wrap justify-center gap-3">
                      <button onClick={() => void loadInline(true)} className="btn-ghost text-sm">Testar novamente</button>
                      {mpvAvailable && <button onClick={() => onSwitchMode('mpv')} className="btn-violet text-sm">Abrir no mpv</button>}
                      <button onClick={onClose} className="rounded-lg border border-white/10 px-5 py-2.5 text-sm font-semibold text-ink-300 transition hover:border-white/25 hover:text-white">Escolher outro canal</button>
                    </div>
                    {altSources.length > 0 && (
                      <div className="mt-5 w-full">
                        <div className="mb-2 text-[10px] font-black uppercase tracking-[0.16em] text-ink-500">
                          Mesma emissora em outras fontes
                        </div>
                        <div className="flex flex-wrap justify-center gap-2" role="list" aria-label="Fontes alternativas">
                          {altSources.map(alt => (
                            <button
                              key={alt.id}
                              role="listitem"
                              onClick={() => { onClose(); setTimeout(() => onPlay(alt, 'inline'), 50) }}
                              className="rounded-lg border border-white/10 bg-bg-elevated px-3 py-1.5 text-xs text-ink-300 transition hover:border-violet-400/30 hover:text-white"
                              title={`${alt.source} · ${alt.url.slice(0, 60)}`}
                            >
                              {alt.source ? friendlySourceName(alt.source) : 'fonte alternativa'}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {status === 'playing' && minimized && !dock && (
                <div className={`absolute inset-x-0 bottom-0 z-20 flex items-center gap-1 bg-gradient-to-t from-black/85 to-transparent p-2 transition-opacity duration-300 ${
                  controlsVisible || keepControls ? 'opacity-100' : 'pointer-events-none opacity-0'
                }`}>
                  <button onClick={togglePlay} className="flex h-9 w-9 items-center justify-center rounded-lg text-white hover:bg-white/10" aria-label={paused ? 'Reproduzir' : 'Pausar'}>
                    {paused ? <Play size={17} fill="currentColor" /> : <Pause size={17} fill="currentColor" />}
                  </button>
                  <button onClick={toggleMute} className="flex h-9 w-9 items-center justify-center rounded-lg text-white hover:bg-white/10" aria-label="Alternar mudo">
                    {muted ? <VolumeX size={17} /> : <Volume2 size={17} />}
                  </button>
                  {onZap && (
                    <>
                      <button onClick={() => onZap(-1)} className="flex h-9 w-9 items-center justify-center rounded-lg text-white hover:bg-white/10" aria-label="Canal anterior"><ChevronUp size={17} /></button>
                      <button onClick={() => onZap(1)} className="flex h-9 w-9 items-center justify-center rounded-lg text-white hover:bg-white/10" aria-label="Próximo canal"><ChevronDown size={17} /></button>
                    </>
                  )}
                </div>
              )}

              {status === 'playing' && !minimized && (
                <div className={`absolute inset-x-0 bottom-0 z-20 flex flex-wrap items-center gap-x-1 gap-y-2 bg-gradient-to-t from-black/85 via-black/40 to-transparent px-2 py-3 transition-opacity duration-300 sm:flex-nowrap sm:gap-3 sm:p-4 ${
                  controlsVisible || keepControls ? 'opacity-100' : 'pointer-events-none opacity-0'
                }`}>
                  {!touchUi && <button onClick={togglePlay} title="Espaço" className="flex h-11 w-11 items-center justify-center rounded-lg text-white hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40" aria-label={paused ? 'Reproduzir' : 'Pausar'}>
                    {paused ? <Play size={20} fill="currentColor" /> : <Pause size={20} fill="currentColor" />}
                  </button>}
                  <button onClick={toggleMute} title="M" className="flex h-11 w-11 items-center justify-center rounded-lg text-white hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40" aria-label="Alternar mudo">
                    {muted ? <VolumeX size={20} /> : volume > 0.5 ? <Volume2 size={20} /> : <Volume1 size={20} />}
                  </button>
                  <input
                    type="range" min={0} max={1} step={0.05}
                    value={muted ? 0 : volume}
                    onChange={e => handleVolume(Number(e.target.value))}
                    // iOS/Android ignoram o volume do <video>: lá vale o botão físico.
                    className="touch-hide w-28 accent-violet-500"
                    aria-label="Volume"
                  />
                  {isVod && playbackDuration > 0 ? (
                    // No celular a linha do tempo ganha a largura toda acima dos botões.
                    <div className="order-first flex basis-full items-center gap-2 px-1 sm:order-none sm:min-w-[12rem] sm:flex-1 sm:basis-auto sm:px-0">
                      <span className="w-12 text-right font-mono text-[11px] text-ink-300">{formatPlaybackTime(playbackPosition)}</span>
                      <SeekBar
                        videoRef={videoRef}
                        position={playbackPosition}
                        duration={playbackDuration}
                        onSeek={handleSeek}
                        deferScrub={isVod && looksProgressive(address) && !isServerStream(address)}
                        formatTime={formatPlaybackTime}
                      />
                      <span className="w-12 font-mono text-[11px] text-ink-300">{formatPlaybackTime(playbackDuration)}</span>
                    </div>
                  ) : (
                    <div className="hidden min-w-0 flex-1 truncate text-xs text-ink-300 sm:block">
                      {guide?.next ? `A seguir: ${guide.next.title} · ${formatClock(guide.next.start)}` : ''}
                    </div>
                  )}
                  <div className="flex-1 sm:hidden" />
                  {onZap && (
                    <div className="flex items-center gap-1">
                      <button onClick={() => onZap(-1)} title="Canal anterior (PageUp)" aria-label="Canal anterior" className="flex h-11 w-11 items-center justify-center rounded-lg text-white hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40">
                        <ChevronUp size={20} />
                      </button>
                      <button onClick={() => onZap(1)} title="Próximo canal (PageDown)" aria-label="Próximo canal" className="flex h-11 w-11 items-center justify-center rounded-lg text-white hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40">
                        <ChevronDown size={20} />
                      </button>
                    </div>
                  )}
                  {onLastChannel && (
                    <button onClick={onLastChannel} title="Último canal (Backspace)" aria-label="Voltar ao último canal" className="flex h-11 w-11 items-center justify-center rounded-lg text-white hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40">
                      <Undo2 size={18} />
                    </button>
                  )}
                  <AudioTrackControl menu={audioMenu} />
                  <SubtitleControl videoRef={videoRef} tracks={channel.subtitles} />
                  {hlsLevels.length > 1 && (
                    <div className="hidden items-center gap-1 sm:flex">
                      <button
                        onClick={() => { if (hlsRef.current) { hlsRef.current.currentLevel = -1; setHlsCurrentLevel(-1) } }}
                        className={`min-h-9 rounded px-3 py-1 text-xs font-bold transition ${hlsCurrentLevel === -1 ? 'bg-violet-500 text-white' : 'text-ink-400 hover:text-white'}`}
                      >Auto</button>
                      {hlsLevels.map((lvl, i) => (
                        <button
                          key={i}
                          onClick={() => { if (hlsRef.current) { hlsRef.current.currentLevel = i; setHlsCurrentLevel(i) } }}
                          className={`min-h-9 rounded px-3 py-1 text-xs font-bold transition ${hlsCurrentLevel === i ? 'bg-violet-500 text-white' : 'text-ink-400 hover:text-white'}`}
                        >
                          {lvl.height > 0 ? `${lvl.height}p` : `${Math.round(lvl.bitrate / 1000)}k`}
                        </button>
                      ))}
                    </div>
                  )}
                  {currentBitrate > 0 && (
                    <span className="hidden whitespace-nowrap font-mono text-[10px] text-ink-500 sm:inline">
                      {currentBitrate >= 1_000_000
                        ? `${(currentBitrate / 1_000_000).toFixed(1)} Mbps`
                        : `${Math.round(currentBitrate / 1000)} kbps`}
                    </span>
                  )}
                  {pipSupported && (
                    <button
                      onClick={togglePictureInPicture}
                      aria-pressed={pictureInPicture}
                      aria-label={pictureInPicture ? 'Sair do Picture-in-Picture' : 'Picture-in-Picture'}
                      title="Picture-in-Picture"
                      className="flex h-11 w-11 items-center justify-center rounded-lg border border-white/15 text-white hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40"
                    >
                      <PictureInPicture2 size={18} />
                    </button>
                  )}
                  <button onClick={toggleFullscreen} className="flex h-11 w-11 items-center justify-center rounded-lg border border-white/15 text-white hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-violet-500/40" aria-label={fullscreen ? 'Sair da tela cheia' : 'Tela cheia'} title={fullscreen ? 'Sair da tela cheia (F)' : 'Tela cheia (F)'}>
                    {fullscreen ? <Minimize size={18} /> : <Maximize size={18} />}
                  </button>
                  <button
                    onClick={() => setShowShortcuts(v => !v)}
                    className="touch-hide flex h-11 w-11 items-center justify-center rounded-lg border border-white/10 text-ink-400 hover:text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40"
                    title="Atalhos de teclado (?)"
                    aria-label="Ver atalhos de teclado"
                  >
                    <Keyboard size={18} />
                  </button>
                </div>
              )}

              {/* Painel de atalhos de teclado */}
              {showShortcuts && (
                <div className="absolute right-4 bottom-16 z-10 rounded-2xl border border-white/15 bg-black/85 p-4 text-xs backdrop-blur-xl" role="dialog" aria-label="Atalhos de teclado">
                  <div className="mb-3 flex items-center justify-between gap-6">
                    <span className="font-black uppercase tracking-wider text-white">Atalhos</span>
                    <button onClick={() => setShowShortcuts(false)} className="text-ink-500 hover:text-white" aria-label="Fechar atalhos"><X size={14} /></button>
                  </div>
                  <table className="w-full border-collapse">
                    <tbody className="space-y-0">
                      {[
                        ['Space', 'Play / Pause'],
                        ['M', 'Mudo'],
                        ['F', 'Tela cheia'],
                        ['↑ / ↓', 'Volume +10% / −10%'],
                        ['PgUp / PgDn', 'Canal anterior / próximo'],
                        ['Backspace', 'Último canal'],
                        ['← / →', 'Voltar / avançar 10s em vídeos'],
                        ['?', 'Mostrar atalhos'],
                        ['Esc', 'Fechar player'],
                      ].map(([key, desc]) => (
                        <tr key={key} className="border-b border-white/5 last:border-0">
                          <td className="py-1.5 pr-4">
                            <kbd className="rounded border border-white/15 bg-white/8 px-2 py-0.5 font-mono text-[10px] text-violet-200">{key}</kbd>
                          </td>
                          <td className="py-1.5 text-ink-300">{desc}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
      </main>

      {dock && (
        <div className="flex min-w-0 flex-1 items-center gap-1 pl-3 pr-1">
          <button onClick={onToggleMinimize} aria-label="Expandir player" className="flex h-full min-w-0 flex-1 flex-col justify-center text-left focus:outline-none">
            <span className="truncate text-sm font-bold text-white">{title}</span>
            <span className="truncate text-[11px] text-ink-400">
              {status === 'error' ? 'Fonte indisponível' : status !== 'playing' ? 'Abrindo…' : buffering ? 'Carregando…' : headerSubtitle}
            </span>
          </button>
          {status === 'playing' && (
            <button onClick={togglePlay} aria-label={paused ? 'Reproduzir' : 'Pausar'} className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-lg text-white focus:outline-none focus:ring-2 focus:ring-violet-500/40">
              {paused ? <Play size={20} fill="currentColor" aria-hidden="true" /> : <Pause size={20} fill="currentColor" aria-hidden="true" />}
            </button>
          )}
          <button onClick={handleClose} aria-label="Fechar player" className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-lg text-ink-300 focus:outline-none focus:ring-2 focus:ring-violet-500/40">
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      )}

      {stage && (
        <section aria-label="Informações do canal" className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-[var(--page-pad)] pb-4 pt-3">
          <div className="mx-auto flex min-h-full max-w-2xl flex-col">
          <div className="mb-4 flex items-center gap-3">
            <div className="h-12 w-12 flex-shrink-0 overflow-hidden rounded-xl border border-white/10 bg-bg-elevated">
              <ChannelLogo channel={channel} className="h-full w-full" size="sm" />
            </div>
            <div className="min-w-0 flex-1">
              <h2 className="truncate text-base font-black leading-tight text-white">{title}</h2>
              <div className="truncate text-xs text-ink-400">{headerSubtitle}</div>
            </div>
            <StatusPill status={status} vod={isVod} waiting={buffering} />
          </div>
          {channelInfo}
          </div>
        </section>
      )}
    </div>
  )
}

// Exportado só para os testes unitários das funções puras de detecção/mensagem.
export { detectKind, detectKindFromContentType, formatPlaybackTime, kindLabel, probeFailureMessage }
