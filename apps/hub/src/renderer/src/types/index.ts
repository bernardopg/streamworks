export interface Channel {
  id: string;
  title: string;
  url: string;
  logo: string;
  logo_candidates?: string[];
  group: string;
  source: string;
  quality: "SD" | "HD" | "FHD" | "4K";
  tvg_id: string;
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
  quality: Channel["quality"];
  qualities: Channel["quality"][];
  variant_count: number;
  primary: ChannelVariant;
  variants: ChannelVariant[];
}

export interface ChannelGroupsResponse {
  ok: boolean;
  total: number;
  offset: number;
  limit: number;
  groups: ChannelGroup[];
}

export interface ChannelsResponse {
  ok: boolean;
  total: number;
  offset: number;
  limit: number;
  channels: Channel[];
}

export interface CategoriesResponse {
  ok: boolean;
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

export interface ValidationPreset {
  id: string;
  label: string;
  workers: number;
  timeout: number;
  hint: string;
}

export interface PresetsResponse {
  ok: boolean;
  default: string;
  presets: ValidationPreset[];
}

export interface StreamProbeResult {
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
      ) => Promise<{ ok: boolean; error?: string }>;
      mpvCheck: () => Promise<{ available: boolean }>;
      shellOpen: (url: string) => Promise<{ ok: boolean; error?: string }>;
      streamProbe: (url: string) => Promise<StreamProbeResult>;
      getServerLogs: () => Promise<LogEntry[]>;
      clearServerLogs: () => Promise<{ ok: boolean }>;
      onServerLog: (cb: (entry: LogEntry) => void) => () => void;
      controlToken: string;
      platform: string;
    };
  }
}
