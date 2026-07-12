# Mapa Do Projeto

## Visão geral

```
iptv/
├── config/        → configuração de fontes, filtros, perfis e GUI
├── src/           → todo o código Python + assets do dashboard web
├── app/           → app desktop Electron/React (Streamworks)
├── data/          → artefatos intermediários e relatórios (gerado pelo pipeline)
├── playlists/     → saídas prontas para consumo e arquivo histórico
├── logs/          → logs de validações completas e cron
├── assets/        → ícones oficiais Streamworks
│   └── Streamworks Design System/ → tokens, guidelines e previews visuais
└── docs/          → documentação
```

---

## Componentes e relação entre eles

### Entrada principal

```
./iptv                → src/iptv_ops.py       → src/iptv_pipeline.py
./streamworks         → src/iptv_ops.py       → src/iptv_pipeline.py
./iptv-gui            → src/iptv_gui.py       → src/iptv_ops.py (via subprocess)
./iptv-app            → app/                  → Electron/React Streamworks
./iptv-launcher       → src/iptv_launcher.py  → hub das superfícies Streamworks
```

### Pipeline interno

```
src/iptv_pipeline.py
  discover_sources()     → data/discovered/
  fetch_sources()        → data/raw/<data>/
    fetch_one_source()   → download_file() → HostRateLimiter, extract_auth()
  merge_playlists()      → playlists/current/master.m3u
  normalize_playlist()   → playlists/current/normalized.m3u
  validate_playlist()    → ValidationCache + HostRateLimiter
    validate_stream()    → playlists/current/functional.m3u
  build_profiles()       → playlists/current/profiles/*.m3u
  build_stats()          → latest.json + histórico para gráficos
  render_dashboard()     → data/dashboard/index.html + latest.json
  archive_outputs()      → playlists/archive/<data>/
  compress_old_data()    → compacta reports/archive antigos em tar.gz
```

### GUI

```
src/iptv_gui.py
  IptvGUI (Tk)
    _WorkerMixin         → worker thread, log pane e cancelamento
    _run_cmd()           → subprocess.Popen (worker thread, não bloqueia UI)
    _tick_queue()        → drena mensagens (max 40/tick × 120ms)
    _refresh_status()    → lê data/dashboard/latest.json
    Sidebar: cards de ação, log pane, métricas
    Configurações: Parâmetros, Proxy/VPN/Tor, Automação, Snapshots, editor de perfis e arquivos editáveis
```

### Servidor Streamworks

```
src/control_room_server.py
  HTTP em 127.0.0.1:8472
  Serve data/dashboard/ + endpoints de API
  GET /api/status + POST /api/update|fetch|merge|normalize|profiles|archive|dashboard
  Iniciado pela GUI ou por ./iptv control-room
```

### Dashboard web

```
render_dashboard() em iptv_pipeline.py
  lê src/webui/index.html   (template com tokens __NOME__)
  lê src/webui/styles.css
  lê src/webui/app.js
  gera data/dashboard/index.html
  gera data/dashboard/latest.json   ← lido pela GUI e pelo browser
```

### Streamworks (Electron)

```
app/
  package.json              → scripts dev/build/preview/start
  src/main/index.ts         → processo principal Electron
  src/preload/index.ts      → ponte segura para o renderer
  src/renderer/src/App.tsx  → interface React
  src/renderer/src/components/
    VideoPlayer.tsx         → reprodução HLS via hls.js
    ChannelCard.tsx         → cards e ações por canal
    Sidebar.tsx             → navegação e filtros
  out/                      → gerado por npm run build; não versionado
```

### Artefatos locais não versionados

```
app/out/                    → build Electron/Vite reproduzível
app/*.tsbuildinfo           → cache incremental do TypeScript
ruvector.db                 → cache binário local de indexação/análise
```

Esses arquivos não são fonte do projeto. Uma instalação limpa recria `app/out/`
com `cd app && npm run build`; os caches podem ser removidos sem afetar o
pipeline, a GUI ou o Streamworks.

---

## Fluxo de dados completo

```
config/sources.txt         ─┐
config/discovery_seeds.txt  ├─ fetch_sources() ─→ data/raw/<data>/
data/discovered/            ─┘

data/raw/<data>/   ─→ merge_playlists() ─→ playlists/current/master.m3u

playlists/current/master.m3u ─→ normalize_playlist() ─→ playlists/current/normalized.m3u
  config/filters.txt (filtros)
  BLOCK_PATTERNS (hardcoded)

playlists/current/normalized.m3u ─→ validate_playlist()
  data/validation_cache.db (cache SQLite TTL 7 dias)
  HostRateLimiter (concorrência por host)
  ─→ playlists/current/functional.m3u
  ─→ playlists/current/qos_best.m3u
  ─→ data/reports/<data>/validation.json
  ─→ data/reports/<data>/ranking.csv
  ─→ data/reports/<data>/qos.json

playlists/current/functional.m3u ─→ build_profiles()
  config/profiles.json
  ─→ playlists/current/profiles/*.m3u

build_stats() + render_dashboard() ─→ data/dashboard/index.html + latest.json
archive_outputs() ─→ playlists/archive/<data>/
```

---

## Estrutura de `config/`

| Arquivo                | Formato                         | Função                         |
| ---------------------- | ------------------------------- | ------------------------------ |
| `sources.txt`          | `name\|url\|group\|notes\|mode` | Fontes diretas de fetch        |
| `discovery_seeds.txt`  | `name\|url\|group\|notes\|mode` | Seeds para crawl automático    |
| `source_allowlist.txt` | um domínio por linha            | Whitelist do crawler           |
| `filters.txt`          | regex, um por linha             | Rejeição durante normalize     |
| `epgs.txt`             | `name\|url\|group\|notes`       | Guias EPG/XMLTV                |
| `profiles.json`        | JSON array                      | Definição dos perfis temáticos |
| `gui_settings.json`    | JSON object                     | Estado persistido pela GUI     |

---

## Estrutura de `data/`

```
data/
  raw/<data>/              → downloads brutos por data
  merged/<data>/           → master consolidado por data
  normalized/<data>/       → biblioteca limpa por data
  validated/<data>/        → functional por data
  reports/<data>/
    fetch.json / fetch.tsv
    merge.json / merged.tsv
    normalize.json
    validation.json        → resultados + cache_hits + ranking + resumo QoS
    qos.json               → score/tier por stream + recomendações
    ranking.csv
  dashboard/
    index.html             → dashboard publicado
    styles.css + app.js    → assets copiados de src/webui/
    latest.json            → métricas ao vivo (lido pela GUI)
    snapshots/             → snapshots internos
    comparisons/           → comparadores visuais
  discovered/<data>/       → resultados do discover
    discovered_sources.txt
    manifest.json
    *.html (cache de páginas crawladas)
  discovered/latest/       → symlink para o discover mais recente
  validation_cache.db      → cache SQLite de resultados de validação
```

---

## Estrutura de `playlists/`

```
playlists/
  current/
    master.m3u             → biblioteca consolidada bruta
    normalized.m3u         → filtrada e normalizada
    functional.m3u         → validada e ranqueada
    qos_best.m3u           → deduplicada por melhor QoS/canal
    profiles/
      *.m3u                → recortes temáticos
  archive/
    <data>/
      master.m3u
      normalized.m3u
      functional.m3u
      profiles/
```

---

## Entradas executáveis

| Executável                  | Descrição                                     |
| --------------------------- | --------------------------------------------- |
| `./iptv`                    | CLI principal (Python puro, sem shell script) |
| `./streamworks`             | Alias local com o nome público do projeto     |
| `./iptv-gui`                | GUI desktop Tk (Python puro)                  |
| `./iptv-app`                | App desktop Electron/React em `app/`          |
| `./iptv-launcher`           | Hub para GUI, app desktop e servidor web      |
| `streamworks.desktop`       | Launcher para menu do sistema                 |

---

## Arquivos-chave para manutenção

Leia nesta ordem para entender o projeto rapidamente:

1. `README.md`
2. `docs/COMMANDS.md`
3. `docs/CONFIGURATION.md`
4. `src/iptv_ops.py` — entry points da CLI, Kodi, automação
5. `src/iptv_pipeline.py` — pipeline, cache, rate limiting, auth
6. `src/iptv_gui.py` — GUI Tk
7. `src/control_room_server.py` — servidor HTTP
8. `app/src/renderer/src/App.tsx` — app Electron/React

---

## Classes e funções principais

### `src/iptv_pipeline.py`

| Símbolo                | Tipo      | Descrição                                                           |
| ---------------------- | --------- | ------------------------------------------------------------------- |
| `SourceSpec`           | dataclass | Declaração de fonte (name, url, group, notes, mode)                 |
| `Entry`                | dataclass | Entrada de playlist (source, url, title, attrs, extra)              |
| `ValidationCache`      | class     | Cache SQLite thread-safe com TTL configurável                       |
| `HostRateLimiter`      | class     | Semáforo por hostname + delay mínimo entre requests                 |
| `extract_auth(url)`    | função    | Extrai Basic Auth ou lê Bearer de env — retorna (url_limpa, header) |
| `fetch_sources()`      | função    | Download paralelo com rate limiting                                 |
| `merge_playlists()`    | função    | Consolida raw em master                                             |
| `normalize_playlist()` | função    | Aplica filtros e deduplicação                                       |
| `validate_playlist()`  | função    | Valida streams com cache + limiter                                  |
| `validate_stream()`    | função    | Testa um stream (ffmpeg → curl → fallback)                          |
| `build_profiles()`     | função    | Gera perfis temáticos                                               |
| `build_stats()`        | função    | Consolida métricas e histórico para dashboard                       |
| `render_dashboard()`   | função    | Gera HTML + JSON do dashboard                                       |
| `archive_outputs()`    | função    | Copia saídas para archive                                           |
| `compress_old_data()`  | função    | Comprime reports e archives antigos                                 |
| `daily_refresh()`      | função    | Pipeline completo                                                   |

### `src/iptv_ops.py`

| Símbolo                   | Tipo   | Descrição                                |
| ------------------------- | ------ | ---------------------------------------- |
| `launch_player()`         | função | Abre URL em mpv/vlc/ffplay               |
| `launch_kodi()`           | função | Configura e abre o Kodi                  |
| `run_full_validation()`   | função | Validação completa com lock de PID e log |
| `automation_cron_line()`  | função | Formata linha de cron                    |
| `automation_exec_start()` | função | Formata ExecStart para systemd           |
| `build_parser()`          | função | Define todos os subcomandos do CLI       |
