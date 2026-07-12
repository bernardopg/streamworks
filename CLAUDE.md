# CLAUDE.md — Guia de Desenvolvimento

Este arquivo fornece contexto completo para o Claude Code trabalhar com este repositório.

---

## Visão Geral do Projeto

**Streamworks** — workspace local para descobrir, baixar, consolidar, normalizar, validar e publicar playlists M3U. O pipeline é puramente Python, com interface CLI e GUI desktop.

### Fluxo principal

```
discover → fetch → merge → normalize → validate → profiles → dashboard → archive
```

| Etapa       | Entrada                          | Saída                              |
| ----------- | -------------------------------- | ---------------------------------- |
| `discover`  | seeds + allowlist                | `data/discovered/`                 |
| `fetch`     | sources.txt + discovered         | `data/raw/<data>/`                 |
| `merge`     | `data/raw/<data>/`               | `playlists/current/master.m3u`     |
| `normalize` | `master.m3u`                     | `playlists/current/normalized.m3u` |
| `validate`  | `normalized.m3u` + cache SQLite  | `playlists/current/functional.m3u` |
| `profiles`  | `functional.m3u` + profiles.json | `playlists/current/profiles/*.m3u` |
| `dashboard` | `latest.json` + templates        | `data/dashboard/index.html`        |
| `archive`   | `playlists/current/`             | `playlists/archive/<data>/`        |

---

## Comandos Diários

```bash
cd /home/bitter/iptv

./iptv update               # fetch → merge → normalize → profiles → dashboard
./iptv validate             # testa streams, gera functional.m3u
./iptv validate --preset fast       # 64 workers, 5s timeout
./iptv validate --preset turbo      # 96 workers, 4s timeout
./iptv validate --preset max        # 128 workers, 4s timeout
./iptv validate --preset moderate   # 32 workers, 15s timeout (padrão equilibrado)
./iptv validate --preset thorough   # 16 workers, 30s timeout
./iptv validate --preset overnight  # 8 workers, 60s timeout (sem pressa)
./iptv full-validation      # validate completo com lock de PID e log dedicado (16w/15s)
./iptv full-validation --preset fast       # full-validation com preset rápido (64w/5s)
./iptv full-validation --preset turbo      # full-validation turbo (96w/4s)
./iptv full-validation --preset max        # full-validation máximo (128w/4s)
./iptv full-validation --preset moderate   # full-validation moderado (32w/15s)
./iptv full-validation --no-cache          # ignora cache na validação
./iptv daily                # ciclo completo (discover → ... → archive)
./iptv dashboard --open     # regenera dashboard e abre no browser

./iptv report-html --date 2026-04-26 --open  # abre relatório HTML da validação
./iptv compare --date-a 2026-04-25 --date-b 2026-04-26  # diff entre dois relatórios
./iptv cache-stats          # estatísticas do cache SQLite
./iptv cache-purge          # remove entradas expiradas
./iptv validate --no-cache  # ignora e descarta o cache

./iptv discover             # crawla seeds e descobre novas fontes M3U
./iptv search "globo"       # busca entradas nas playlists atuais
./iptv parse                # imprime TSV da playlist (uso com fzf)

./iptv-gui                  # abre GUI desktop
```

### Pipeline granular (baixo nível)

```bash
python3 src/iptv_pipeline.py discover --max-links 500 --workers 8
python3 src/iptv_pipeline.py fetch --workers 32 --timeout 45
python3 src/iptv_pipeline.py merge
python3 src/iptv_pipeline.py normalize
python3 src/iptv_pipeline.py validate --workers 16 --timeout 12 --preset fast
python3 src/iptv_pipeline.py compare --date-a 2026-04-25 --date-b 2026-04-26
python3 src/iptv_pipeline.py profiles
python3 src/iptv_pipeline.py dashboard
python3 src/iptv_pipeline.py archive
python3 src/iptv_pipeline.py daily
python3 src/iptv_pipeline.py search --query "globo" --limit 20
python3 src/iptv_pipeline.py parse   # TSV para uso com fzf
```

---

## Testes

O projeto tem **suite de testes automatizados** com pytest.

```bash
python3 -m pytest tests/              # todos os testes Python (314 em 2026-05-31)
python3 -m pytest tests/ -v           # verbose com nome de cada teste
python3 -m pytest tests/test_reports.py -v   # arquivo específico
python3 -m pytest tests/ -k "validate"       # filtro por nome
python3 -m pytest tests/ -q --tb=short       # saída compacta
```

### Estrutura de testes

| Arquivo                           | Escopo                                                     | Testes |
| --------------------------------- | ---------------------------------------------------------- | ------ |
| `tests/conftest.py`               | Fixtures: `project_env`, `make_m3u`                        | —      |
| `tests/test_parse_extinf.py`      | `parse_extinf`, `parse_playlist_file`, `render_extinf`     | 36     |
| `tests/test_validate_pipeline.py` | `validate_playlist` com mock HTTP                          | 19     |
| `tests/test_integration.py`       | `merge_playlists`, `normalize_playlist`, pipeline completo | 19     |
| `tests/test_reports.py`           | `render_validation_report_html`, `compare_validations`     | 18     |
| `tests/test_profiles.py`          | `profile_matches` com sources/groups/languages/regions     | 21     |
| `tests/test_fuzzing.py`           | Robustez do parser com M3U malformado e aleatório          | 39     |
| `tests/test_benchmarks.py`        | Baselines de parse, merge e normalize com fixtures grandes | 5      |

### Padrão de isolamento

O `conftest.py` usa `monkeypatch` para redirecionar **todas** as globais de path do pipeline para diretórios temporários:

```python
# conftest.py — fixture project_env
monkeypatch.setattr(iptv_pipeline, "CONFIG_DIR", tmp_config)
monkeypatch.setattr(iptv_pipeline, "REPORTS_DIR", tmp_reports)
monkeypatch.setattr(iptv_pipeline, "VALIDATION_CACHE_PATH", tmp_cache)
# ... todas as demais
```

**Armadilha conhecida:** argumentos default de funções e `__init__` capturados na definição da classe **não** são afetados por monkeypatch. A `ValidationCache` usa `path: Path | None = None` com resolução tardia no body — esse padrão deve ser mantido em qualquer nova cache.

Para mockar `validate_stream`:

```python
from unittest.mock import patch
with patch.object(iptv_pipeline, "validate_stream", side_effect=minha_funcao):
    validate_playlist(...)
```

---

## Variáveis de Ambiente

### Fetch e download

| Variável                     | Padrão        | Descrição                         |
| ---------------------------- | ------------- | --------------------------------- |
| `IPTV_USER_AGENT`            | Chrome 124 UA | User-Agent nas requisições        |
| `IPTV_FETCH_TIMEOUT`         | `45`          | Timeout HTTP por fonte (segundos) |
| `IPTV_FETCH_WORKERS`         | `32`          | Threads de download paralelo      |
| `IPTV_FETCH_RETRIES`         | `1`           | Tentativas em caso de falha       |
| `IPTV_FETCH_LIMIT`           | `0`           | Baixar só N fontes (0 = todas)    |
| `HTTP_PROXY` / `HTTPS_PROXY` | —             | Proxy HTTP padrão POSIX           |
| `NO_PROXY`                   | —             | Hosts excluídos do proxy          |

### Validação

| Variável                | Padrão   | Descrição                                      |
| ----------------------- | -------- | ---------------------------------------------- |
| `IPTV_TIMEOUT`          | `20`     | Timeout por stream (segundos)                  |
| `IPTV_WORKERS`          | `32`     | Threads de validação paralela                  |
| `VALIDATION_LIMIT`      | `0`      | Validar só N streams (0 = todos)               |
| `IPTV_CACHE_TTL`        | `604800` | Validade do cache em segundos (0 = desativa)   |
| `IPTV_HOST_CONCURRENCY` | `48`     | Máximo de conexões simultâneas por hostname    |
| `IPTV_HOST_DELAY_MS`    | `0`      | Delay mínimo entre requests ao mesmo host (ms) |

### Alertas e execução headless

| Variável         | Padrão | Descrição                                           |
| ---------------- | ------ | --------------------------------------------------- |
| `IPTV_NO_NOTIFY` | —      | `1` desativa notificações desktop via `notify-send` |

### Autenticação

| Variável             | Padrão | Descrição                                                            |
| -------------------- | ------ | -------------------------------------------------------------------- |
| `IPTV_BEARER_<HOST>` | —      | Bearer token para host específico (HOST em MAIÚSCULAS_COM_UNDERLINE) |

### Descoberta

| Variável                  | Padrão  | Descrição                                 |
| ------------------------- | ------- | ----------------------------------------- |
| `IPTV_DISCOVER_WORKERS`   | `8`     | Threads para crawl paralelo               |
| `IPTV_DISCOVER_CACHE_TTL` | `86400` | Cache TTL de páginas crawladas (segundos) |

### Alertas e debug

| Variável                 | Padrão | Descrição                                        |
| ------------------------ | ------ | ------------------------------------------------ |
| `IPTV_ALERT_DROP_PCT`    | `30`   | Queda em pp que dispara alerta de falha em massa |
| `IPTV_ALERT_MIN_ENTRIES` | `50`   | Volume mínimo para avaliar alerta                |
| `IPTV_DEBUG`             | —      | `1` para imprimir tracebacks completos no stderr |

---

## Arquitetura

### Layout de componentes

```
src/iptv_pipeline.py   ← pipeline puro (todas as funções de dados)
        ↑
src/iptv_ops.py        ← CLI wrapper (./iptv), integração Kodi, automação
        ↑
./iptv                 ← entry point executável

src/iptv_gui.py        ← GUI Tk (dark/light theme, worker thread, log pane)
        ↓
src/control_room_server.py  ← HTTP server (localhost:8472, mpv IPC, HLS proxy)

app/                  ← app Electron/React moderno
app/src/main/index.ts ← main process: backend Python, protocolo iptv://, probe, mpv/ffmpeg
app/src/renderer/     ← renderer React: navegação, busca, favoritos, VideoPlayer

src/webui/             ← templates HTML/CSS/JS do dashboard
```

### Camadas e responsabilidades

- **`iptv_pipeline.py`** — toda a lógica de dados: parse, cache, rate limiting, autenticação, validação, HTML reports, comparação histórica. Sem dependências de GUI ou I/O de usuário.
- **`iptv_ops.py`** — CLI e integração com sistemas externos (Kodi, systemd, cron, mpv). Importa de `iptv_pipeline` e despacha subcomandos.
- **`iptv_gui.py`** — dispara subprocessos do `./iptv` via `subprocess.Popen`, drena stdout para o painel de log, persiste tema/proxy e edita perfis. Não chama o pipeline diretamente.
- **`control_room_server.py`** — servidor HTTP local com endpoints para play/stop mpv, status Kodi, HLS proxy reverso e jobs REST (`/api/status`, `/api/update`, `/api/fetch`, `/api/merge`, `/api/normalize`, `/api/profiles`, `/api/archive`, `/api/dashboard`). Importa de `iptv_pipeline` e `iptv_ops`.
- **`app/`** — app desktop Electron/React. O main process sobe o servidor Python local, registra o protocolo privilegiado `iptv://stream`, faz probes HTTP com `net.request`, segue redirects, executa `mpv`/`ffmpeg` quando necessário e entrega streams sem CORS ao renderer. O renderer usa `VideoPlayer.tsx` para escolher entre HLS, MPEG-TS, DASH, vídeo nativo e fallback externo.

### Plano ativo de frontend responsivo

O plano ativo para tornar o renderer Electron/Web impecável no iPad 6ª geração
está em `docs/ELECTRON_IPAD_RESPONSIVE_PLAN.md`. Comece por esse documento antes
de alterar layout, sidebar, hero, cards, busca, player ou painéis internos.

Alvos principais: iPad 6ª geração em iPadOS 17.7.11 (`768x1024` retrato,
`1024x768` paisagem), touch-first, sem dependência de hover, sem overflow
horizontal e mantendo a experiência desktop do Electron.

### Playback do app Electron

O player embutido deve aproximar o comportamento do `mpv` para fontes IPTV live,
mas sem mascarar incompatibilidades do Chromium/MSE. Consulte também
`docs/PLAYBACK.md`, que é a referência operacional detalhada.

Arquivos centrais:

| Arquivo | Responsabilidade |
| ------- | ---------------- |
| `app/src/main/index.ts` | `iptv://stream`, probe de headers/redirects, rewrite de manifests HLS, relays HLS→TS, transcode com ffmpeg, flags Electron/Wayland. |
| `app/src/renderer/src/components/VideoPlayer.tsx` | Detecção de tipo efetivo, fallback HLS→MPEG-TS→MP4 transcodificado, controles e status visual. |
| `app/src/renderer/src/api/client.ts` | Helpers para `proxyUrl`, `hlsTsProxyUrl` e `hlsTranscodeProxyUrl`. |
| `app/src/renderer/src/types/index.ts` | Contrato `StreamProbeResult`, incluindo `finalUrl`. |
| `app/src/renderer/src/components/VideoPlayer.test.tsx` | Regressões do player e fallbacks. |

Regras importantes:

1. Não marque HLS/MPEG-TS como “playing” apenas por `MANIFEST_PARSED`, `canplay` ou `playing`; aguarde `loadeddata`, que confirma frame real no `<video>`.
2. O probe precisa seguir redirects e retornar `finalUrl`. URLs `.m3u8` podem virar MPEG-TS contínuo (`.ts`), caso em que abrir `hls.js` diretamente causa timeout ou tela preta.
3. O proxy `iptv://stream` não pode fazer `arrayBuffer()` em streams binários infinitos antes de confirmar que são manifests HLS. Leia o primeiro chunk para sniff e continue repassando o corpo como stream.
4. Ordem de fallback para HLS:
   - `hls.js` com `iptv://stream?url=...`;
   - relay HLS→TS com `iptv://stream?mode=hls-ts&url=...` para `mpegts.js`;
   - transcode local com `ffmpeg` em `iptv://stream?mode=hls-transcode&url=...`, copiando vídeo e convertendo áudio incompatível para AAC em MP4 fragmentado.
5. Band Sports (1080p) é um caso conhecido: HLS TS com H.264 1080p + áudio MP2. `mpv` toca; Chromium/hls.js/mpegts.js podem não estabilizar. O fallback final usa `ffmpeg -c:v copy -c:a aac -movflags frag_keyframe+empty_moov+default_base_moof -f mp4` e player nativo.
6. Cazé TV FHD usa HEVC/H.265; não reintroduza `--disable-gpu` como “correção” para warnings Vulkan/Wayland, pois isso pode quebrar decode/renderização de vídeo. As flags atuais devem preservar GPU e desabilitar apenas Vulkan/surface problemáticos.
7. XSports é um caso conhecido de `.m3u8` que redireciona para `.ts`; respeitar `finalUrl` evita abrir bytes TS com `hls.js`.

Validação mínima para mudanças no player:

```bash
cd app
npm run typecheck
npm run test:unit -- --run src/renderer/src/components/VideoPlayer.test.tsx
npm run test:unit
npm run build
cd ..
./iptv-app
```

Para streams reais, use `ffprobe` para confirmar codecs e um smoke via Electron/CDP quando mexer em `iptv://stream`, `ffmpeg` ou fallback de player.

### Fluxo de dados detalhado

```
config/sources.txt ──┐
config/discovery/    ├─→ fetch_sources() ─→ data/raw/<data>/<grupo>/<nome>.m3u
data/discovered/   ──┘

data/raw/<data>/  ─→ merge_playlists()  ─→ playlists/current/master.m3u
                                           data/reports/<data>/merge.json

master.m3u ─→ normalize_playlist()  ─→ playlists/current/normalized.m3u
               config/filters.txt           ↑ filtra esquemas não-media
               BLOCK_PATTERNS               ↑ rejeita javascript:, file:// etc.
               config/filters.txt (regex)   data/reports/<data>/normalize.json

normalized.m3u ─→ validate_playlist()
                   data/validation_cache.db (SQLite TTL 24h)
                   HostRateLimiter (semáforo por hostname + delay)
                   validate_stream() via ffmpeg → curl → HTTP
                   _compute_validation_baseline() (alerta queda ≥ 30pp)
                   render_validation_report_html()
                   ─→ playlists/current/functional.m3u
                   ─→ data/reports/<data>/validation.json
                   ─→ data/reports/<data>/ranking.csv
                   ─→ data/reports/<data>/report.html

functional.m3u ─→ build_profiles()
                   config/profiles.json (sources, groups, include/exclude,
                                         languages, regions)
                   ─→ playlists/current/profiles/*.m3u

compare_validations(date_a, date_b)
  ─→ data/reports/<date_b>/compare_<a>_vs_<b>.json

build_stats() + render_dashboard()
  ─→ data/dashboard/index.html + latest.json

archive_outputs()
  ─→ playlists/archive/<data>/
```

---

## Classes e Funções Principais

### `src/iptv_pipeline.py`

#### Estruturas de dados

| Símbolo      | Tipo      | Descrição                                                           |
| ------------ | --------- | ------------------------------------------------------------------- |
| `SourceSpec` | dataclass | Fonte declarada: `name, url, group, notes, mode`                    |
| `Entry`      | dataclass | Entrada de playlist: `source, url, title, attrs, extra, raw_extinf` |

#### Classes de infraestrutura

| Símbolo           | Tipo  | Descrição                                                                                                         |
| ----------------- | ----- | ----------------------------------------------------------------------------------------------------------------- |
| `ValidationCache` | class | Cache SQLite thread-safe, TTL configurável. `path=None` resolve em tempo de chamada (necessário para monkeypatch) |
| `HostRateLimiter` | class | Semáforo por hostname + delay mínimo entre requests. `borrow(url)` é context manager                              |

#### Parse e serialização

| Símbolo                              | Descrição                                                    |
| ------------------------------------ | ------------------------------------------------------------ |
| `parse_extinf(line)`                 | Parseia linha `#EXTINF` → `(attrs_dict, title)`              |
| `render_extinf(entry, rich)`         | Gera linha `#EXTINF` com attrs ordenados e escaped           |
| `parse_playlist_file(path, source)`  | Dispatcher: detecta formato (M3U/XSPF/PLS) e delega          |
| `parse_xspf(path, source)`           | Parseia XSPF via ElementTree com suporte a namespace         |
| `parse_pls(path, source)`            | Parseia PLS via configparser                                 |
| `_parse_m3u_file(path, source)`      | Parseia M3U/M3U8 linha a linha                               |
| `detect_playlist_format(path)`       | Detecta formato por extensão e conteúdo das primeiras linhas |
| `write_playlist(path, entries, ...)` | Serializa lista de Entry para arquivo M3U                    |

#### Pipeline

| Símbolo                                    | Descrição                                                                                   |
| ------------------------------------------ | ------------------------------------------------------------------------------------------- |
| `discover_sources(max_links, workers)`     | Crawla seeds em paralelo, extrai URLs M3U                                                   |
| `fetch_sources(timeout, workers, ...)`     | Download paralelo com rate limiting e auth                                                  |
| `fetch_one_source(spec, out_dir, ...)`     | Baixa uma fonte, retorna dict com status                                                    |
| `merge_playlists(input_root)`              | Consolida raw → master (dedup por URL)                                                      |
| `normalize_playlist(input_file)`           | Aplica filtros, rejeita esquemas não-media, dedup                                           |
| `validate_playlist(input_file, ...)`       | Valida streams com cache + limiter, gera relatório                                          |
| `validate_stream(url, timeout, ...)`       | Testa um stream via ffmpeg → curl → HTTP                                                    |
| `build_profiles()`                         | Gera recortes temáticos segundo profiles.json                                               |
| `profile_matches(entry, profile)`          | Testa se entry bate critérios: sources, groups, hosts, include, exclude, languages, regions |
| `build_stats()`                            | Consolida métricas e histórico de validações para o dashboard                               |
| `render_dashboard(stats)`                  | Gera HTML + JSON do dashboard a partir de templates                                         |
| `archive_outputs(today)`                   | Copia saídas correntes para arquivo histórico                                               |
| `compress_old_data(min_age_days, dry_run)` | Comprime reports/archive antigos em `tar.gz`                                                |
| `daily_refresh()`                          | Executa pipeline completo em sequência                                                      |

#### Relatórios e análise

| Símbolo                                        | Descrição                                                     |
| ---------------------------------------------- | ------------------------------------------------------------- |
| `render_validation_report_html(report, dir)`   | Gera `report.html` dark-theme com métricas, ranking e falhas  |
| `compare_validations(date_a, date_b)`          | Diff entre dois validation.json; salva JSON e retorna dict    |
| `_compute_validation_baseline(today, ranking)` | Compara com últimos 7 dias, emite alerta se queda ≥ threshold |
| `build_stats()`                                | Agrega métricas de todos os relatórios para latest.json       |

#### Utilitários

| Símbolo                         | Descrição                                                     |
| ------------------------------- | ------------------------------------------------------------- |
| `feedback(message, level)`      | Canal único de logging → stderr `[level] message`             |
| `extract_auth(url)`             | Extrai Basic Auth ou lê Bearer de env → `(url_limpa, header)` |
| `read_json_file(path, default)` | Lê JSON com fallback seguro                                   |
| `read_lines(path)`              | Lê arquivo com detecção automática de encoding                |
| `slugify(text)`                 | Sanitiza para `[a-zA-Z0-9-]` (path-safe)                      |
| `VALIDATION_PRESETS`            | Dict com presets fast/turbo/max/moderate/thorough/overnight   |

### `src/iptv_ops.py`

| Símbolo                           | Descrição                                                           |
| --------------------------------- | ------------------------------------------------------------------- |
| `run_full_validation()`           | Validate completo com lock PID, log dedicado, dashboard de fallback |
| `launch_player(url, player)`      | Abre URL em mpv/vlc/ffplay                                          |
| `launch_kodi(list_path, epg_url)` | Configura e abre o Kodi                                             |
| `write_systemd_user_unit()`       | Instala systemd timer; verifica linger se daemon não ativo          |
| `run_update()`                    | Executa fetch → merge → normalize → profiles → dashboard            |
| `build_parser()`                  | Define todos os subcomandos do CLI                                  |

---

## Segurança

Pontos validados (P2-AUDIT-002):

- **Injeção de shell:** zero `shell=True` em todo o codebase. Todos os `subprocess.run()` usam listas.
- **Path traversal:** `resolve_static()` em `control_room_server.py` usa `.resolve()` + verificação de parent. `slugify()` permite só `[a-zA-Z0-9-]`.
- **XSS:** `render_validation_report_html()` usa `html.escape()` em todo conteúdo dinâmico. Dashboard usa `html.escape()` para tokens e base64 para payload. `app.js` usa `escapeHtml()` em todos os `innerHTML`.
- **URLs maliciosas:** `normalize_playlist()` rejeita entradas com esquema não-media (bloqueia `javascript:`, `file://`, etc.). `openBtn.href` em `app.js` valida `https?://` antes de atribuir.
- **CSRF:** não aplicável (servidor local sem autenticação nem side-effects externos).

---

## Padrões de Design

1. **Config → Pipeline → Output** — arquivos de config são a única fonte de verdade; saídas são determinísticas e reprodutíveis.
2. **Staged data** — cada etapa escreve arquivos intermediários; re-executar uma etapa não exige re-fetch.
3. **Concorrência via ThreadPoolExecutor** — fetch e validate usam `concurrent.futures` com worker count configurável.
4. **M3U como transporte** — playlists são o formato canônico; todos os parsers (M3U/XSPF/PLS) produzem `Entry` uniforme.
5. **Logging via `feedback()`** — canal único para stderr: `[info]`, `[warn]`, `[error]`. Nunca `print(..., file=sys.stderr)` diretamente no pipeline.
6. **CLI-first, GUI-optional** — toda lógica em `iptv_pipeline.py`; GUI é wrapper sobre subprocessos `./iptv`.
7. **Snapshots diários determinísticos** — cada run cria artefatos em `data/<etapa>/<data>/` e arquiva em `playlists/archive/<data>/`.
8. **Monkeypatch-friendly** — globais de path (`CONFIG_DIR`, `REPORTS_DIR`, etc.) e `VALIDATION_CACHE_PATH` são sempre resolvidos em tempo de chamada, não em tempo de definição.

---

## Fluxo de Trabalho para Desenvolvimento

### Adicionar nova fonte

```bash
echo "nome|https://host.tv/lista.m3u|grupo|notas" >> config/sources.txt
./iptv update
grep "host.tv" playlists/current/master.m3u | head -5
```

### Adicionar filtro de limpeza

```bash
echo "padrao-ruido" >> config/filters.txt
python3 -c "import re; re.compile('padrao-ruido')"  # validar regex
./iptv normalize
```

### Criar perfil temático

Adicionar a `config/profiles.json`:

```json
{
  "slug": "pt-br-esportes",
  "title": "Brasil — Esportes",
  "languages": ["portuguese"],
  "regions": ["br"],
  "include": ["esporte", "futebol", "sport"],
  "exclude": ["+18", "adult"],
  "prefer_validated": true,
  "max_entries": 500
}
```

```bash
./iptv profiles
ls playlists/current/profiles/
```

### Comparar validações de dois dias

```bash
./iptv compare --date-a 2026-04-25 --date-b 2026-04-26
cat data/reports/2026-04-26/compare_2026-04-25_vs_2026-04-26.json | python3 -m json.tool
```

### Gerar e abrir relatório HTML

```bash
./iptv validate
./iptv report-html --date $(date +%Y-%m-%d) --open
```

### Agendar automação

```bash
# Via cron
./iptv install-cron --schedule "0 2 * * *" --command daily

# Via systemd
./iptv install-systemd-user --calendar '*-*-* 02:00:00' --command daily
./iptv status-systemd-user
```

---

## Performance

| Etapa       | Bottleneck                  | Escala com                                       |
| ----------- | --------------------------- | ------------------------------------------------ |
| `fetch`     | Banda e servidores upstream | `--workers`, `--timeout`                         |
| `normalize` | CPU (regex)                 | Single-thread; ~instante para <100k entradas     |
| `validate`  | I/O de rede                 | `--workers`, `--timeout`; preset `fast` = 64w/5s |
| `discover`  | Banda + parse HTML          | `IPTV_DISCOVER_WORKERS`, cache TTL               |
| `dashboard` | Negligível                  | ~100ms para 10k entradas                         |

### Presets de validação

| Preset      | Workers | Timeout | Uso recomendado                             |
| ----------- | ------- | ------- | ------------------------------------------- |
| `fast`      | 64      | 5s      | Triagem rápida, banda boa                   |
| `turbo`     | 96      | 4s      | Melhor custo/benefício para listas grandes  |
| `max`       | 128     | 4s      | Máxima velocidade, hardware/rede robustos   |
| `moderate`  | 32      | 15s     | Uso cotidiano                               |
| `thorough`  | 16      | 30s     | Validação cuidadosa                         |
| `overnight` | 8       | 60s     | Run noturno sem pressa                      |

---

## Navegação de Arquivos

| Arquivo                      | Leia quando quiser...                        |
| ---------------------------- | -------------------------------------------- |
| `README.md`                  | Visão geral de usuário                       |
| `docs/COMMANDS.md`           | Referência completa de comandos              |
| `docs/CONFIGURATION.md`      | Formato de cada arquivo de config            |
| `docs/PROJECT_MAP.md`        | Mapa de componentes e fluxo de dados         |
| `docs/GUI.md`                | Interface gráfica e atalhos                  |
| `docs/KODI.md`               | Integração com Kodi                          |
| `docs/IOS_ACCESS.md`         | Rodar e acessar o app em iPad/iPhone (PWA)   |
| `src/iptv_pipeline.py`       | Pipeline, cache, auth, validação, relatórios |
| `src/iptv_ops.py`            | CLI, Kodi, automação                         |
| `src/iptv_gui.py`            | GUI Tk dark/light-theme                      |
| `src/control_room_server.py` | Servidor HTTP local                          |
| `src/webui/`                 | Templates HTML/CSS/JS                        |
| `tests/`                     | Suite de testes (pytest)                     |
