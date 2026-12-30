import type { VodSection } from '@/lib/cinemaSections'

export interface CatalogMetadata {
  channel_key?: string;
  strategy?: string;
  confidence?: number;
  country?: string;
  language?: string;
  kind?: string;
  genre?: string;
  quality?: string;
  validation_status?: 'ok' | 'failed' | string;
  logo_status?: string;
}

/** Legenda externa já convertida pelo servidor (ADD-06). */
export interface SubtitleTrack {
  /** Caminho no backend (`/api/addons/subtitle?url=…`). */
  url: string;
  lang: string;
  label: string;
  /** De onde veio, para distinguir duas legendas da mesma língua. */
  source?: string;
}

export interface Channel {
  id: string;
  title: string;
  url: string;
  headers?: Record<string, string>;
  /** ADD-18: chaves ClearKey do fluxo DASH (`KID -> chave`, hexadecimal). */
  clear_keys?: Record<string, string>;
  logo: string;
  logo_candidates?: string[];
  group: string;
  /** Grupo cru declarado pela fonte, preservado pela canonicalização (D11). */
  group_raw?: string;
  /** Gênero canônico detectado pela taxonomia (D11). */
  genre?: string;
  source: string;
  /** Edição da fonte (ISO-3166 maiúsculo); vazio quando a fonte não declara país. */
  country?: string;
  quality: "SD" | "HD" | "FHD" | "4K";
  tvg_id: string;
  /** Enriquecimento opcional do catálogo do mesmo snapshot, sem URL adicional. */
  catalog?: CatalogMetadata;
  /** Categorias do backend às quais o canal pertence. */
  categories?: string[];
  /** Legendas externas do título (addons). */
  subtitles?: SubtitleTrack[];
  /**
   * Chave do "continuar assistindo" quando difere do id: título de addon é o
   * mesmo (`addon:tipo:id`) qualquer que seja o addon ou o stream que tocou.
   */
  progress_key?: string;
  /**
   * Outras fontes do mesmo filme ou episódio, a que tocou na frente. O título
   * leva o id de uma delas: quando essa sai do catálogo, é por estas que ele
   * é reencontrado.
   */
  source_ids?: string[];
  /** Áudio da fonte de VOD (`dublado`, `dual`, `legendado`); vazio quando ela não diz. */
  audio?: string;
  /**
   * Nome do card de onde o canal foi aberto ("ESPN"). O título da fonte
   * ("ESPN 4K", "BAND SPORTS [FHD]") muda a cada troca de fonte; o player
   * mostra este nome enquanto existir.
   */
  card_name?: string;
  /** ADD-11: a qual série o episódio pertence e os ids públicos do título. */
  title_ref?: TitleRef;
  /** O link vence: o player pede outro por aqui antes de cada abertura. */
  temporary?: TemporaryStream;
  /**
   * ADD-07: torrent que a conta debrid entrega. O player pede o link ao abrir;
   * `url` fica vazia, ou é o motor de torrent quando ele está ligado.
   */
  debrid?: DebridStream;
  /** ADD-21: NZB ou AceStream. O player pede o endereço ao abrir; `url` fica vazia. */
  resolver?: ResolverStream;
}

/** O que o servidor precisa para entregar um NZB ou um AceStream. */
export interface ResolverStream {
  kind: 'nzb' | 'acestream';
  id: string;
  filename: string;
  /** Nome da conta ou do motor, para o texto da espera. */
  name: string;
}

/** O que o servidor precisa para resolver um torrent pela conta debrid. */
export interface DebridStream {
  info_hash: string;
  file_idx: number | null;
  filename: string;
  /** Nome do serviço, para o texto da espera. */
  name: string;
}

/**
 * O que identifica um título fora deste aparelho: serve para achar o próximo
 * episódio, reabrir um título de addon sem a URL e marcar no Trakt e no SIMKL.
 */
export interface TitleRef {
  series_id?: string;
  series_title?: string;
  season?: number;
  episode?: number;
  /** Tipo com que o addon conhece o título (`series`, `anime`…). */
  addon_type?: string;
  /** Ids da obra; em episódio, os da série. */
  imdb?: string;
  tmdb?: number;
}

/** Identificação de um stream de addon cujo link vence (portal Stalker). */
export interface TemporaryStream {
  type: string;
  id: string;
  alt?: string[];
  addon: string;
  name: string;
  title: string;
  /** Posição entre os streams iguais (mesmo addon, nome e título). */
  position: number;
}

/** Uma das fontes de um título do Cinema, na ordem em que o player as tenta. */
export interface VodSource {
  id: string;
  title: string;
  url: string;
  headers?: Record<string, string>;
  quality?: string;
  audio?: string;
  language?: string;
  source: string;
}

export interface VodItem {
  id: string;
  title: string;
  year?: number | null;
  country: string;
  language: string;
  genre: string;
  quality?: string;
  logo: string;
  url: string;
  headers?: Record<string, string>;
  source: string;
  season?: number | null;
  episode?: number | null;
  /** Nome do episódio; `null` quando ninguém o tem, ausente em servidor antigo. */
  episode_title?: string | null;
  audio?: string;
  meta?: VodMeta | null;
  /** Visão por título: gêneros canônicos, o principal primeiro. */
  genres?: string[];
  source_count?: number;
  /** Visão por título: as fontes, a melhor primeiro (servidor antigo não manda). */
  sources?: VodSource[];
}
/** Ficha do TMDB (e notas do OMDb) anexada pelo backend a filmes e séries. */
export interface VodMeta {
  tmdb_id: number;
  imdb_id: string;
  poster_path: string;
  backdrop_path: string;
  title: string;
  original_title: string;
  year?: number | null;
  overview: string;
  genres: string[];
  runtime?: number | null;
  seasons?: number | null;
  episodes?: number | null;
  status: string;
  network: string;
  certification: string;
  vote?: number | null;
  vote_count: number;
  directors: string[];
  cast: { name: string; character: string; profile_path: string }[];
  imdb_rating?: number | null;
  metascore?: number | null;
  rt: string;
}
export interface VodSeries {
  id: string;
  title: string;
  year?: number | null;
  country: string;
  language: string;
  genre: string;
  logo: string;
  episode_count: number;
  season_count: number;
  genres?: string[];
  audio?: string;
  meta?: VodMeta | null;
}
export interface VodFacet { value: string; count: number }
export interface VodSummary {
  ok: boolean;
  available: boolean;
  run_id?: string | null;
  built_at?: string;
  movies: number;
  series: number;
  recordings: number;
  episodes: number;
  countries: VodFacet[];
  genres: VodFacet[];
  /** Visão por título: os gêneros de cada aba. Programas não têm gênero canônico. */
  genres_by?: { movies: VodFacet[]; series: VodFacet[] };
  /** ADD-23: seções do Cinema com títulos no catálogo próprio (servidor antigo não manda). */
  sections?: VodSection[];
}
export interface VodListResponse<T> {
  ok: boolean;
  available: boolean;
  /** Ordem entregue; ausente em servidor anterior à ordem padrão. */
  sort?: 'featured' | 'title';
  total: number;
  offset: number;
  limit: number;
  items: T[];
}
export interface VodEpisodesResponse {
  ok: boolean;
  available: boolean;
  series: VodSeries | null;
  season?: number;
  seasons: { season: number; episode_count: number }[];
  items: VodItem[];
}
export interface Category {
  slug: string;
  title: string;
  count: number;
}

/** Uma fonte/qualidade específica de um canal. É um Channel + rótulo do popup. */
export interface ChannelVariant extends Channel {
  label: string;
}

/** Canal agrupado: um nome-base (ex: "ESPN 2") com N variantes (fonte/qualidade). */
export interface ChannelGroup {
  key: string;
  display_name: string;
  brand: string;
  logo: string;
  logo_candidates?: string[];
  group: string;
  group_raw?: string;
  genre?: string;
  /** País ISO-3166 detectado no título/metadados, quando confiável. */
  country?: string;
  quality: Channel["quality"];
  qualities: Channel["quality"][];
  variant_count: number;
  catalog?: CatalogMetadata;
  categories?: string[];
  primary: ChannelVariant;
  variants: ChannelVariant[];
}

export interface ChannelGroupsResponse {
  ok: boolean;
  run_id?: string | null;
  total: number;
  offset: number;
  limit: number;
  countries?: { country: string; count: number }[];
  /** Contagens por filtro do índice único (servidor novo). */
  facets?: Partial<Record<string, { value: string; label: string; count: number }[]>>;
  groups: ChannelGroup[];
}

export interface ChannelsResponse {
  ok: boolean;
  run_id?: string | null;
  total: number;
  offset: number;
  limit: number;
  channels: Channel[];
}

export interface CategoriesResponse {
  ok: boolean;
  run_id?: string | null;
  categories: Category[];
}

export interface MpvState {
  running: boolean;
  socket: string;
  idle?: boolean;
  pause?: boolean;
  title?: string;
  path?: string;
}

export interface BackendStateResponse {
  ok: boolean;
  api_version?: number;
  capabilities?: string[];
  mpv: MpvState;
  mpv_available?: boolean;
  dashboard: string;
  hls_proxy: boolean;
  web_app?: boolean;
  backend_mode?: 'docker-local' | 'local-process' | string;
  versions?: VersionsOverview;
}

export interface KodiStatus {
  kodi_binary: string;
  pvr_iptvsimple: "installed" | "missing" | string;
  checked_addon_dirs: string[];
  missing_inputstreams: string[];
  settings_file: string;
  settings_exists: boolean;
  default_playlist: string;
  default_playlist_exists: boolean;
}

export interface KodiStatusResponse {
  ok: boolean;
  kodi: KodiStatus;
}

/** Mediana dos runs do preset em data/performance_history.json. */
export interface PresetBenchmark {
  runs: number;
  validate_seconds: number | null;
  total_seconds: number | null;
  urls: number | null;
  valid: number | null;
  success_rate: number | null;
  kinds: string[];
  last_date: string | null;
}

export interface ValidationPreset {
  id: string;
  label: string;
  workers: number;
  timeout: number;
  hint: string;
  description?: string;
  benchmark?: PresetBenchmark | null;
  /** Segundos de validação: benchmark do preset ou extrapolação de outro. */
  estimate_seconds?: number | null;
  /** 'benchmark' ou o id do preset usado na extrapolação. */
  estimate_basis?: string | null;
}

export interface OperationsRun {
  status?: string;
  preset?: string;
  started_at?: string;
  finished_at?: string;
  duration?: number | string;
  exit_code?: number;
  slot?: string;
  requested_by?: string;
  last_log?: string;
}

export interface ScheduledJob {
  id: string;
  label: string;
  description: string;
  scheduled: boolean;
  cron?: string;
  when?: string;
  next_run?: string | null;
  last_activity?: string;
  last_run?: OperationsRun;
}

export interface IntegrationStatus {
  id: string;
  label: string;
  description: string;
  configured: boolean;
  missing: string[];
}

export interface NetworkOverview {
  observed: boolean;
  observed_at?: string;
  run_id?: string;
  run_kind?: string;
  vpn_on?: boolean;
  vpn_label?: string;
  egress?: { ip?: string; city?: string; country?: string; organization?: string };
  dns?: { unbound: boolean; resolvers: string[] };
  tor_socks?: boolean;
  http_proxy?: boolean;
}

/** OPS-03: revisões do host e do cálculo, run do índice e dos derivados. */
export interface VersionsOverview {
  status: 'ok' | 'warn' | string;
  code_revision: string | null;
  compute: {
    main?: string | null;
    checkout?: string | null;
    branch?: string | null;
    dirty?: boolean;
    image?: string | null;
    image_revision?: string | null;
    recorded_at?: string | null;
  } | null;
  index: {
    run_id: string | null;
    built_at: string | null;
    cards: number | null;
    urls: number | null;
    matches_published: boolean;
  } | null;
  published_run_id: string | null;
  derivatives: {
    run_id?: string | null;
    kind?: string | null;
    status?: string | null;
    failed_steps?: string[];
    steps?: Record<string, { status?: string; seconds?: number; detail?: string; at?: string }>;
    updated_at?: string | null;
  } | null;
  /** AUD-07: fichas do Cinema no host; ausente em backends antigos. */
  metadata?: {
    available: boolean;
    movies?: number;
    series?: number;
    omdb_pending?: number;
    updated_at?: string | null;
  } | null;
  warnings: string[];
}

/** CAT-03: auditoria de classificação do último run publicado. */
export interface ClassificationOverview {
  available: boolean;
  run_id?: string | null;
  generated_at?: string | null;
  cards?: number | null;
  total?: number;
  totals?: Record<string, number>;
  keywords?: { keyword: string; profile: string; cards: number }[];
  families?: { key: string; family: string; genre: string; expected: string }[];
}

/** OPS-05: latência das rotas /api/ do processo do Control Room. */
export interface LatencyOverview {
  window: number;
  min_samples: number;
  routes: { route: string; count: number; p50_ms: number; p95_ms: number; max_ms: number; limit_ms: number | null }[];
  alerts: { route: string; p95_ms: number; limit_ms: number; count: number }[];
}

/** GET /api/operations/overview — nunca traz valores de segredos. */
export interface OperationsOverviewResponse {
  ok: boolean;
  generated_at: string;
  network: NetworkOverview;
  schedule: { available: boolean; timezone: string | null; jobs: ScheduledJob[] };
  integrations: IntegrationStatus[];
  runs: Record<string, OperationsRun>;
  queue: { id?: string; kind?: string; preset?: string; status?: string; requested_by?: string; created_at?: string } | null;
  /** Ausente em backends anteriores ao OPS-03. */
  versions?: VersionsOverview;
  /** Ausente em backends anteriores à CAT-03. */
  classification?: ClassificationOverview;
  /** Ausente em backends anteriores à OPS-05. */
  latency?: LatencyOverview;
}

export interface PresetsResponse {
  ok: boolean;
  default: string;
  presets: ValidationPreset[];
}

/** Contadores de enriquecimento do último pipeline run (D10/D11). */
export interface RunInsights {
  ok: boolean;
  date?: string;
  logos?: {
    sibling_reuse_enabled: boolean;
    reused_from_sibling: number;
    streams_with_accessible_logo: number;
    streams_with_logo_after_reuse: number;
    adopted_logos: number;
  };
  categories?: {
    canonical_groups: boolean;
    canonical_groups_applied: number;
    distinct_groups: number;
    top_groups: [string, number][];
  };
}

export interface RunHistoryResults {
  total: number;
  valid: number;
  published: number;
  invalid: number;
  cache_hits: number;
}

export interface RunHistoryQuality {
  ok: boolean;
  errors: string[];
  transient_pct: number;
  held_pct: number;
  gate_mode: string;
  gate_max_transient_pct: number;
  valid_drop_pct: number | null;
}

export interface RunHistoryConnection {
  schema?: string;
  collected_at?: string;
  run_id?: string | null;
  run_kind?: string | null;
  preset?: string | null;
  hostname?: string;
  summary?: string;
  egress?: {
    ip?: string | null;
    country?: string | null;
    city?: string | null;
    organization?: string | null;
    asn_organization?: string | null;
    mullvad_exit_ip?: boolean;
    source?: string;
  } | null;
  vpn?: {
    active?: boolean;
    client?: string | null;
    client_connected?: boolean;
    client_status?: string | null;
    default_interface?: string | null;
    tunnel_interface?: boolean;
  } | null;
  dns?: {
    resolv_conf?: string[];
    iptv_nameservers_env?: string | null;
    unbound?: boolean | string;
  } | null;
  proxy?: {
    http_proxy?: string | null;
    https_proxy?: string | null;
    all_proxy?: string | null;
    no_proxy?: string | null;
    tor_socks?: boolean;
    tor_reachable?: boolean;
  } | null;
}

export interface RunHistoryEntry {
  run_id: string;
  kind: 'full' | 'daily' | string;
  preset: string;
  /** `interrupted`: ficou "running" além do prazo sem registrar conclusão (AUD-42). */
  status: 'completed' | 'ok' | 'failed' | 'running' | 'skipped' | 'interrupted' | 'unknown' | string;
  exit_code: number | null;
  started_at: string;
  finished_at: string | null;
  duration: string | null;
  results: RunHistoryResults | null;
  quality: RunHistoryQuality | null;
  connection: RunHistoryConnection | null;
  has_snapshot: boolean;
  is_active: boolean;
  /** Motivo do pulo ou da falha (`lock_busy`, `lock_timeout`...). */
  reason?: string | null;
  /** PIPE-04: run esperando o lock dos jobs pesados. */
  lock_wait?: { since: string; holder: string | null } | null;
  /** Segundos que o run esperou o lock antes de começar. */
  lock_waited_s?: number | null;
}

export interface RunHistoryResponse {
  ok: boolean;
  runs: RunHistoryEntry[];
  /** AUD-42: `false` quando este backend não publica runs (o host de
   * publicação recebe snapshots prontos). Backends antigos não mandam o
   * campo; a ausência vale como `true`. */
  can_activate?: boolean;
  /** Explicação exibida quando `can_activate` é `false`. */
  activate_hint?: string | null;
}

export interface ActivateRunResponse {
  ok: boolean;
  error?: string;
  run_id?: string;
  status?: string;
}

export interface RemoteJobProgress {
  completed: number;
  total: number;
  percent: number;
  valid: number;
  invalid: number;
}

export interface RemoteJobStatus {
  kind: 'full-validation' | 'daily' | string;
  status: 'running' | 'success' | 'failed' | 'unknown' | string;
  preset?: string | null;
  started_at?: string | null;
  updated_at?: string | null;
  progress?: RemoteJobProgress | null;
  duration?: string | null;
  exit_code?: number | null;
  log?: string | null;
}

export interface RemoteStatusResponse {
  ok: boolean;
  configured: boolean;
  error?: string;
  schema_version?: number;
  generated_at?: string;
  host?: string;
  active_job?: RemoteJobStatus | null;
  last_full_validation?: RemoteJobStatus | null;
  last_pipeline?: {
    status: string;
    started_at?: string | null;
    finished_at?: string | null;
    duration?: string | null;
    updated_at?: string | null;
    log?: string | null;
  } | null;
  catalog?: {
    functional: number;
    normalized: number;
    updated_at?: string | null;
  };
  cache?: {
    entries: number;
    valid: number;
    invalid: number;
  };
  system?: {
    disk_percent: number;
    disk_free_bytes: number;
  };
  /** E6/R9: saúde agregada do polling do bot; null quando nunca registrada. */
  telegram?: {
    status: 'ok' | 'degraded' | 'outage' | string;
    consecutive_failures?: number | null;
    total_retries?: number | null;
    last_error_class?: string | null;
    outage_since?: string | null;
    recovered_at?: string | null;
    updated_at?: string | null;
  } | null;
}

export interface StreamProbeResult {
  playbackUrl?: string
  playbackContext?: string;
  ok: boolean;
  status?: number;
  contentType?: string;
  finalUrl?: string;
  error?: string;
  errorCode?: string;
}

export interface PlayerState {
  channel: Channel | null;
  isOpen: boolean;
  mode: "inline" | "mpv";
  /** Variantes (fonte/qualidade) do mesmo canal, para troca ao vivo no player. */
  variants?: ChannelVariant[];
  /** Mini-player no canto: a biblioteca continua navegável por trás. */
  minimized?: boolean;
}

export interface LogEntry {
  ts: number;
  level: "info" | "warn" | "error";
  source: "server" | "main" | "renderer";
  text: string;
}

declare global {
  interface Window {
    electron?: {
      mpvPlay: (
        url: string,
        title: string,
        headers?: Record<string, string>,
        live?: boolean,
      ) => Promise<{ ok: boolean; error?: string }>;
      mpvCheck: () => Promise<{ available: boolean }>;
      /** A janela do mpv que tocava esta URL fechou. */
      onMpvClosed?: (cb: (url: string) => void) => () => void;
      shellOpen: (url: string) => Promise<{ ok: boolean; error?: string }>;
      streamProbe: (url: string, headers?: Record<string, string>) => Promise<StreamProbeResult>;
      getWindowPreferences: () => Promise<{ minimizeToTray: boolean; trayAvailable: boolean; flatpak?: boolean }>;
      setMinimizeToTray: (enabled: boolean) => Promise<{ minimizeToTray: boolean; trayAvailable: boolean; flatpak?: boolean }>;
      windowMinimize: () => Promise<void>;
      windowToggleMaximize: () => Promise<{ maximized: boolean }>;
      windowClose: () => Promise<void>;
      getServerLogs: () => Promise<LogEntry[]>;
      clearServerLogs: () => Promise<{ ok: boolean }>;
      onServerLog: (cb: (entry: LogEntry) => void) => () => void;
      takeAddonLink?: () => Promise<string | null>;
      onAddonLink?: (cb: () => void) => () => void;
      /** Muda só no Flatpak, que usa uma porta própria. */
      backendUrl?: string;
      controlToken: string;
      platform: string;
    };
  }
}
