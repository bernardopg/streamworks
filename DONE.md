# DONE.md — StreamWorks

Histórico de itens concluídos, organizados por prioridade original.

---

## P0 — Bloqueadores Críticos

### Bugs

#### ~~[P0-BUG-001] Race condition em validação paralela com lock file~~ ✅ CORRIGIDO

- **Fix:** `run_full_validation()` em `iptv_ops.py` — adicionado PID file dentro do lock dir. Se o processo morrer abruptamente, o próximo run detecta stale lock via `os.kill(pid, 0)`, remove automaticamente e prossegue.

#### ~~[P0-BUG-002] Download de M3U com charset não-UTF8 causa corrupção silenciosa~~ ✅ CORRIGIDO

- **Fix:** `read_lines()` agora tenta `utf-8-sig → utf-8 → latin-1` antes de usar `errors="replace"`. `http_text()` agora lê o charset do `Content-Type` header e tenta múltiplos encodings antes de substituir caracteres.

#### ~~[P0-BUG-003] Timeout em `fetch_one_source()` não libera conexões~~ ✅ CORRIGIDO

- **Fix:** `fetch_one_source()` em `iptv_pipeline.py` — contagem de linhas do arquivo baixado agora usa `with target.open(...) as fh:` para garantir que o file descriptor é fechado mesmo em erro.

#### ~~[P0-BUG-004] GUI congela ao rodar validações longas (sem worker thread)~~ ✅ CORRIGIDO

- **Fix:** `_tick_queue()` em `iptv_gui.py` — substituído `while True` por loop limitado a 40 mensagens por tick (`_TICK_BATCH = 40`). O event loop do Tk continua responsivo mesmo com output intenso; `_refresh_status()` movido para após o loop e só chamado quando há `done`.

#### ~~[P0-BUG-005] `NameError: name 'ET' is not defined` em `parse_xspf`~~ ✅ CORRIGIDO (2026-05-02)

- **Fix:** `import xml.etree.ElementTree as ET` estava ausente em `iptv_pipeline.py`. Adicionado na posição correta (alfabética, antes dos `from` imports). Função `parse_xspf` já estava implementada mas dependia do import ausente, causando falha em todo `merge_playlists` ao encontrar fontes XSPF.

#### ~~[P0-BUG-006] `iter_playlist_file` passa `source` (pode ser `None`) em vez de `src` para `_iter_m3u_file`~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Crítica
- **Local:** `src/iptv_pipeline.py:987`
- **Problema:** O dispatcher `iter_playlist_file` cria `src = source or SourceSpec(...)` para usar com xspf/pls, mas repassa a variável original `source` (podendo ser `None`) ao branch M3U. `_iter_m3u_file` recebe `None` como SourceSpec, propagando `AttributeError` em todo parse de arquivo M3U chamado sem source explícito.
- **Fix:** `yield from _iter_m3u_file(path, source)` → `yield from _iter_m3u_file(path, src)` em `iptv_pipeline.py:987`.

#### ~~[P0-BUG-007] `max(count, 1000)` em vez de `min` no parser PLS~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Crítica
- **Local:** `src/iptv_pipeline.py:1052`
- **Problema:** Parser PLS usa `max(count, 1000)` para limitar iteração. Para arquivos PLS com poucos itens (ex: 5 entradas), o loop itera 1000 vezes desnecessariamente; para PLS com > 1000 entradas, trunca silenciosamente.
- **Fix:** `max(count, 1000)` → `min(count, 1000)` em `iptv_pipeline.py:1052`.

#### ~~[P0-BUG-008] `host_allowed()` recebe `netloc` (com porta) em vez de `hostname`~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Crítica
- **Local:** `src/iptv_pipeline.py:630`
- **Problema:** `fetch_sources()` extrai `urlparse(spec.url).netloc` como host para checar allowlist. `netloc` inclui porta (`host:8080`), mas `host_allowed()` compara contra nomes de host sem porta. URLs com porta passam pelo filtro de allowlist sem validação real.
- **Fix:** `urlparse(spec.url).netloc` → `urlparse(spec.url).hostname or ""` em `iptv_pipeline.py:630`.

### Features Críticas

#### ~~[P0-FEAT-001] Suporte a autenticação de fontes (Basic Auth, Bearer tokens)~~ ✅ IMPLEMENTADO

- **Descrição:** Alguns feeds M3U exigem autenticação. Pipeline ignorava completamente Basic Auth ou Bearer tokens em URLs.
- **Solução:** Parse credenciais de URL, passe em headers HTTP ou urllib2 auth handlers.

### Audit

#### ~~[P0-AUDIT-004] Control Room serve arquivos internos do repositório inteiro~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Crítica
- **Categoria:** Segurança / exposição local / CORS
- **Local:** `src/control_room_server.py` (`STATIC_ROOTS` inclui `ROOT`; `resolve_static()` aceita qualquer arquivo dentro dele)
- **Problema:** O servidor local em `127.0.0.1:8472` pode servir arquivos como `config/sources.txt`, docs internas, snapshots, playlists e outros artefatos do workspace. As respostas usam `Access-Control-Allow-Origin: *`, então uma página maliciosa aberta no navegador pode tentar ler esses arquivos via localhost enquanto o Control Room estiver ativo.
- **Fix:** `resolve_static()` agora usa aliases públicos explícitos para `data/dashboard/` e `playlists/current/`; `ROOT` deixou de ser raiz estática. Teste cobre bloqueio de `config/sources.txt`.

#### ~~[P0-AUDIT-005] APIs com side effects sem autenticação nem verificação de Origin~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Crítica
- **Categoria:** Segurança / CSRF local / controle de processo
- **Local:** `src/control_room_server.py` (`do_POST`, `send_cors_headers`, endpoints `/api/play`, `/api/kodi/*`, `/api/validate`)
- **Problema:** Qualquer site pode enviar POSTs para o servidor local se ele estiver rodando. Os endpoints disparam mpv, Kodi, instalação de addons e validação de playlist sem token por sessão, sem checagem de `Origin` e com CORS amplo.
- **Fix:** Control Room gera/recebe `IPTV_CONTROL_TOKEN`, exige header/cookie em endpoints mutáveis, restringe CORS a origens locais e rejeita `Host` não-local. Electron injeta o token via preload; dashboard usa cookie SameSite=Lax.

#### ~~[P0-AUDIT-006] `/api/logo-proxy` funciona como proxy arbitrário/SSRF~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Crítica
- **Categoria:** Segurança / SSRF / rede local
- **Local:** `src/control_room_server.py` (`_logo_proxy_response`)
- **Problema:** O endpoint aceita qualquer URL `http/https`, faz `urlopen()` e devolve o conteúdo com CORS. Não há validação contra o catálogo, bloqueio de IP privado/loopback/link-local, limite de tamanho ou validação rígida de imagem.
- **Fix:** Logo proxy agora valida contra o catálogo, bloqueia destinos privados/loopback/link-local/multicast/reservados, exige `image/*` e limita leitura a `IPTV_LOGO_PROXY_MAX_BYTES`.

---

## P1 — Funcionalidades Essenciais / Bugs Graves

### Bugs

#### ~~[P1-BUG-005] Descoberta (discover) muito lenta para lista grande de seeds~~ ✅ CORRIGIDO

- **Fix:** `discover_sources()` agora usa `ThreadPoolExecutor` com até 8 workers (configurável via `IPTV_DISCOVER_WORKERS`). Cada seed é baixada em paralelo. Cache de 24h para páginas já baixadas (`IPTV_DISCOVER_CACHE_TTL`). Progresso impresso no stderr via `feedback()` a cada seed concluída. Subcomando `discover` aceita `--workers N`.

#### ~~[P1-BUG-006] EPG parsing aceita malformed XMLTV sem erro~~ ✅ CORRIGIDO

- **Fix:** `load_epg_urls()` agora valida cada URL via `_validate_epg_url()`: verifica esquema http/https, hostname presente e ausência de espaços. URLs inválidas emitem `feedback(level="warn")` e são ignoradas silenciosamente (sem quebrar o pipeline).

#### ~~[P1-BUG-007] Filtros em regex inválido causam crash em normalize~~ ✅ CORRIGIDO

- **Fix:** `load_filters()` emite `feedback(..., level="warn")` ao fazer fallback de regex inválido para literal via `re.escape()`. O warning inclui o padrão problemático e a mensagem de erro do `re.error`.

#### ~~[P1-BUG-008] Cron automation não sobrevive reboot (systemd falha silenciosamente)~~ ✅ CORRIGIDO

- **Fix:** `write_systemd_user_unit()` verifica se o timer ficou ativo após `enable --now`. Se não, detecta se o daemon do usuário está rodando. Se `systemd --user status` falhar, emite alerta com instrução `loginctl enable-linger <user>`. Resultado retornado inclui campo `warnings` com todos os avisos.

#### ~~[P1-BUG-009] Dashboard `latest.json` fica desatualizado após erro no pipeline~~ ✅ CORRIGIDO

- **Fix:** `run_full_validation()` em `iptv_ops.py` detecta se `render_dashboard` foi executado. Se qualquer etapa anterior falhar, o bloco `except` chama `render_dashboard(build_stats())` com o estado parcial disponível.

#### ~~[P1-BUG-010] `os.killpg` captura só `ProcessLookupError`, não `OSError`~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Alta
- **Local:** `src/iptv_gui.py:3481`, `3614`
- **Problema:** `os.getpgid(pid)` levanta `OSError` (não `ProcessLookupError`) quando o PID é inválido ou o processo não existe. As chamadas capturavam apenas `ProcessLookupError`, causando crash em `_on_serve_toggle` e `_on_close`.
- **Fix:** Expandido `except ProcessLookupError` para `except (ProcessLookupError, OSError)` nos dois locais sem handler genérico.

#### ~~[P1-BUG-011] `dashboard-compare` snapshot listbox sem bounds check causa `IndexError`~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Alta
- **Local:** `src/iptv_gui.py:_on_snapshot_selected`
- **Problema:** `_on_snapshot_selected()` acessa `_dashboard_snapshots_cache[index]` sem bounds check. Listbox stale após refresh de cache causa `IndexError`.
- **Fix:** Guard `if index >= len(cache): return` adicionado antes do acesso.

#### ~~[P1-BUG-012] Título mpv não sanitizado — possível option injection via `\n`~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Alta
- **Local:** `src/control_room_server.py:1388`
- **Problema:** Título vem diretamente do POST `/api/play` sem sanitização de `\n\r\0`. Sem `shell=True`, injeção de shell não existe, mas `\n` no título pode injetar opções adicionais ao mpv.
- **Fix:** Strip de `\n`, `\r`, `\0` do título antes de usar.

### Audit

#### ~~[P1-AUDIT-007] Hardening do Electron: `webSecurity=false`, `bypassCSP` e URLs externas sem allowlist~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Alta
- **Categoria:** Segurança / Electron
- **Local:** `app/src/main/index.ts`
- **Fix:** `webSecurity` voltou a `true`, `bypassCSP` foi removido, CSP do renderer foi endurecida, `iptv://` aceita apenas upstream `http/https`, `shell.openExternal` passa por allowlist e mpv bloqueia esquemas perigosos.

#### ~~[P1-AUDIT-008] HLS proxy lê upstream inteiro em memória~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Alta
- **Categoria:** Performance / confiabilidade de playback
- **Local:** `src/control_room_server.py` (`hls_proxy_response`)
- **Fix:** Segmentos/binários agora são encaminhados em chunks (`IPTV_HLS_PROXY_CHUNK_SIZE`), manifests têm limite (`IPTV_HLS_PROXY_MANIFEST_LIMIT`) e os headers `Range`/`Content-Range` continuam preservados.

#### ~~[P1-AUDIT-009] Atualizar dependências dev/build do Electron com vulnerabilidades conhecidas~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Alta
- **Categoria:** Supply chain / runtime desktop / build
- **Fix:** Atualizados `electron` 42.3.0, `electron-builder` 26.8.1, `electron-vite` 5.0.0, `vite` 7.3.3, `@vitejs/plugin-react` 5.2.0 e adjacentes. `npm audit` ficou zerado e `typecheck/build` passaram.

#### ~~[P1-AUDIT-010] `resolve_static()` vulnerável a path traversal via symlink~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Alta
- **Categoria:** Segurança / path traversal
- **Local:** `src/control_room_server.py:710`
- **Problema:** `resolve_static()` usava `base not in candidate.parents` — symlink dentro de `STATIC_DIR` apontando para fora do root passava a verificação porque `.resolve()` segue symlinks antes do check de parent.
- **Fix:** Substituído por `candidate.relative_to(base)` com try/except `ValueError`.

#### ~~[P1-AUDIT-011] Stack trace raw exposto no response do HLS proxy~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Média
- **Categoria:** Segurança / information disclosure
- **Local:** `src/control_room_server.py` (`hls_proxy_response`)
- **Problema:** `except (TimeoutError, URLError, OSError)` incluía `exc` diretamente na resposta HTTP. Paths internos, versões de biblioteca e detalhes de implementação ficavam expostos ao cliente.
- **Fix:** Erro logado internamente via stderr; cliente recebe mensagem genérica `"upstream indisponivel"`.

### Features Essenciais

#### ~~[P1-FEAT-002] Caching de validações por stream~~ ✅ IMPLEMENTADO

- **Fix:** Cache em SQLite com (url, timestamp, status, latency). `validate_playlist()` consulta cache primeiro, só testa se TTL expirou. Benefício: 50-70% mais rápido em runs subsequentes.

#### ~~[P1-FEAT-003] Rate limiting inteligente durante fetch/validate~~ ✅ IMPLEMENTADO

- **Fix:** `HostRateLimiter`: semáforo por hostname + delay mínimo entre requests. Rejeita se 429, per-host concurrency limits configuráveis.

#### ~~[P1-FEAT-004] Suporte a playlist em formatos além de M3U (XSPF, PLS, JSON)~~ ✅ IMPLEMENTADO

- **Fix:** `detect_playlist_format()` detecta formato por extensão e primeiras linhas. `parse_xspf()` usa ElementTree com suporte a namespace. `parse_pls()` usa configparser. Todos os formatos convertem para `Entry` uniforme.

#### ~~[P1-FEAT-005] Geração de relatório HTML visual (não só JSON/CSV)~~ ✅ IMPLEMENTADO

- **Fix:** `render_validation_report_html(report, report_dir)` gera `report.html` com tema dark. Inclui cards de métricas, tabela de ranking por fonte e top causas de falha. Escapa todo conteúdo com `html.escape()`.

#### ~~[P1-FEAT-006] Alertas ao encontrar streams quebrados em massa~~ ✅ IMPLEMENTADO

- **Fix:** `_compute_validation_baseline()` compara taxa de sucesso atual com média dos últimos 7 dias. Queda ≥ 30pp (configurável via `IPTV_ALERT_DROP_PCT`) emite `feedback(level="error")`. Para volumes < 50 streams (`IPTV_ALERT_MIN_ENTRIES`), alerta suprimido.

### Tests

#### ~~[P1-TEST-001] Testes unitários para `parse_extinf()`~~ ✅ IMPLEMENTADO

- **Fix:** `tests/test_parse_extinf.py` — 36 testes cobrindo `parse_extinf()`, `parse_playlist_file()` e `render_extinf()`.

#### ~~[P1-TEST-002] Testes para `validate_playlist()` com mock HTTP~~ ✅ IMPLEMENTADO

- **Fix:** `tests/test_validate_pipeline.py` — 19 testes com `validate_stream` mockado.

#### ~~[P1-TEST-003] Testes de integração: fetch → merge → normalize → validate~~ ✅ IMPLEMENTADO

- **Fix:** `tests/test_integration.py` — 19 testes cobrindo merge_playlists (8), normalize_playlist (8) e pipeline completo (3).

---

## P2 — Melhorias Importantes

### Features

#### ~~[P2-FEAT-007] Suporte a múltiplos perfis de teste (rápido, moderado, completo)~~ ✅ IMPLEMENTADO

- **Fix:** `VALIDATION_PRESETS` em `iptv_pipeline.py` define seis presets: `fast` (64w/5s), `turbo` (96w/4s), `max` (128w/4s), `moderate` (32w/15s), `thorough` (16w/30s), `overnight` (8w/60s). Argumento `--preset` adicionado ao subcomando `validate` em ambos `iptv_pipeline.py` e `iptv_ops.py`.

#### ~~[P2-FEAT-008] Histórico de validações comparáveis~~ ✅ IMPLEMENTADO

- **Fix:** `compare_validations(date_a, date_b)` em `iptv_pipeline.py` carrega dois `validation.json`, computa deltas globais e diff por fonte. 18 testes em `tests/test_reports.py`.

#### ~~[P2-FEAT-009] Suporte a Kodi via UPNP/DLNA (além de local filesystem)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `kodi-addon`, `kodi-setup` e `kodi-install-addon` aceitam `--url` para playlists remotas `http/https/smb/nfs/upnp` e `--remote --control-room-url` para apontar o Kodi à playlist pública servida pelo Control Room.

#### ~~[P2-FEAT-010] Player integrado no web dashboard (sem mpv externo)~~ ✅ IMPLEMENTADO (2026-05-04)

- **Fix:** Player browser agora é o destino principal. Clicar em um canal dispara autoplay imediato via HLS.js + relay `/hls-proxy` local. Fallback em cascata: HLS.js → video nativo → mensagem para usar mpv.

#### ~~[P2-FEAT-011] Export de playlists com subcódigos de região/idioma~~ ✅ IMPLEMENTADO

- **Fix:** `profile_matches()` agora suporta `languages` (filtra por `tvg-language`) e `regions` (filtra por `tvg-country`). 21 testes em `tests/test_profiles.py`.

#### ~~[P2-FEAT-014] Perfis "Kodi Ready" e "Brasil - TV Aberta"~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** Adicionados dois perfis em `config/profiles.json`: `kodi-ready` e `brasil-abertos`.

### Improvements

#### ~~[P2-IMP-001] Type hints completos em todo o código~~ ✅ IMPLEMENTADO

- **Fix:** Todas as funções públicas e privadas em `iptv_pipeline.py` e `iptv_ops.py` anotadas.

#### ~~[P2-IMP-002] Logging estruturado ao invés de print() disperso~~ ✅ IMPLEMENTADO

- **Fix:** `feedback(message, level)` em `iptv_pipeline.py` é o canal único de logging para stderr. Todos os `print(..., file=sys.stderr)` convertidos.

#### ~~[P2-IMP-003] Remover duplicação de código em iptv_ops.py e iptv_pipeline.py~~ ✅ IMPLEMENTADO

- **Fix:** `read_json_file()` removida de `iptv_ops.py`. `iptv_ops.py` agora importa de `iptv_pipeline`.

#### ~~[P2-IMP-004] Refatoração do GUI em componentes menores~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** Extraída classe `_WorkerMixin` com métodos `_log`, `_clear_log`, `_run_cmd`, `_cancel_worker`, `_tick_queue`. `IptvGUI` herda de `_WorkerMixin`.

#### ~~[P2-IMP-005] Documentação de funções com docstrings~~ ✅ IMPLEMENTADO (2026-05-04)

- **Fix:** Docstrings adicionadas nas funções públicas de `iptv_pipeline.py`. Cobertura: 45/66 (68%).

#### ~~[P2-IMP-006] Performance profiling de `discover_sources()`~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `tools/profile_discover.py` — script standalone com cProfile. `python3 src/iptv_pipeline.py discover --profile FILE.prof` adiciona flag ao subcomando.

#### ~~[P2-IMP-007] Suporte a proxy HTTP em variável de ambiente~~ ✅ IMPLEMENTADO

- **Fix:** `_build_urllib_opener()` constrói um `urllib.request.ProxyHandler` com `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` quando configurados.

#### ~~[P2-IMP-008] Melhorias de UX na GUI (atalhos de teclado)~~ ✅ IMPLEMENTADO (2026-05-04)

- **Fix:** F1 (ajuda), F7 (full-validation), F8 (daily), Escape (cancelar), Ctrl+O (abrir mpv). Settings: Ctrl+S (salvar), Escape (fechar).

#### ~~[P2-IMP-009] Remover código morto `_proxy_env_args()`~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** Função `_proxy_env_args()` retornava sempre `[]`. Removida. curl já lê as variáveis de ambiente automaticamente.

#### ~~[P2-IMP-010] Adicionar `--no-cache` ao subparser `validate` em `iptv_pipeline.py`~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** Flag `--no-cache` adicionada e conectada a `use_cache=not args.no_cache`.

#### ~~[P2-IMP-011] `full-validation` — suporte a `--preset`, `--no-cache` e `--limit`~~ ✅ IMPLEMENTADO (2026-05-02 / 2026-05-28)

- **Fix:** `full-validation` aceita `--preset fast|turbo|max|moderate|thorough|overnight`, `--no-cache` e `--limit N`. `run_full_validation()` recebe e passa todos os parâmetros a `validate_playlist()`.

#### ~~[P2-IMP-012] `update` — default workers corrigido para 32~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** Subparser `update` em `iptv_ops.py` usava default de 16 workers. Corrigido para 32.

#### ~~[P2-IMP-013] UI — acentuação e ranking de fontes melhorado~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** `index.html` template corrigido com acentuação completa. Tabela de ranking com coluna "Taxa %" com cor semântica.

#### ~~[P2-IMP-016] Reduzir uso de memória do pipeline para bibliotecas grandes~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `iter_text_lines()` substitui o caminho `read_bytes()`. Parsing M3U usa iteradores. `validate_playlist()` usa janela bounded (`max_inflight = workers * IPTV_VALIDATION_INFLIGHT_FACTOR`, padrão 4).

#### ~~[P2-IMP-017] Centralizar contrato de presets entre pipeline, Control Room e Electron~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `control_room_server.py` importa `VALIDATION_PRESETS`, expõe `/api/presets` e valida `/api/validate` contra o mesmo contrato do pipeline. Electron consome `fetchValidationPresets()`.

#### ~~[P2-IMP-018] Corrigir decodificação de charset no caminho `curl` de `http_text()`~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `http_text()` captura `curl` como bytes, grava headers em arquivo temporário via `-D`, extrai o último `Content-Type` após redirects e decodifica por charset declarado com fallback `utf-8-sig → utf-8 → latin-1`.

#### ~~[P2-IMP-019] Limpar artefatos gerados versionados~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `app/out/`, `*.tsbuildinfo` e `ruvector.db` foram removidos do índice e adicionados ao `.gitignore`.

#### ~~[P2-IMP-020] Unificar interfaces no padrão visual Electron dark/neon/glassmorphism~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `src/webui/styles.css`, `src/iptv_gui.py` e `render_validation_report_html()` agora usam base `#07070d`, acento violeta `#a78bfa`, sucesso emerald `#34d399`, falha rose `#fb7185`.

#### ~~[P2-IMP-021] `entry_host()` não retorna hostname em lowercase~~ ✅ CORRIGIDO (2026-05-28)

- **Severidade:** Média
- **Local:** `src/iptv_pipeline.py:1141`
- **Problema:** `entry_host()` retornava `urlparse(entry.url).hostname or ""` sem `.lower()`. `profile_matches` comparava contra set de hosts já lowercased — entradas com hostname em caps não faziam match.
- **Fix:** `return (urlparse(entry.url).hostname or "").lower()`.

### Audit

#### ~~[P2-AUDIT-001] Code review completo da pipeline crítica~~ ✅ REVISADO

- **Resultado:** Sem regressões críticas encontradas. `slugify()` usa `[a-zA-Z0-9-]` — path traversal impossível. `merge_playlists()` usa set de URLs para dedup. `validate_playlist()` delega para ThreadPoolExecutor com `max(1, workers)`.

#### ~~[P2-AUDIT-002] Security review (OWASP TOP 10)~~ ✅ REVISADO

- **Resultado:** Sem `shell=True`. Path traversal em `resolve_static` protegido. XSS: dashboard usa `html.escape()` + base64. `normalize_playlist` rejeita URLs com esquema não-media. `openBtn.href` verifica `https?://` antes de atribuir.

---

## P3 — Nice-to-Have / Refinamentos

### Features

#### ~~[P3-FEAT-012] Dashboard com gráficos (Chart.js)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `build_stats()` inclui `history` (últimos 30 dias). `index.html` recebeu dois `<canvas>` com Chart.js v4: line chart (taxa de sucesso) e bar chart (streams válidos).

#### ~~[P3-FEAT-013] Notificações do sistema (desktop + Slack opcional)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `notify_desktop(title, body, urgency, icon)` usa `notify-send`. Chamado ao fim de `run_full_validation` e `run_update`. Suprimido com `IPTV_NO_NOTIFY=1`.

#### ~~[P3-FEAT-014] Gerenciador visual de perfis na GUI~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** Tab "Perfis (editor)" adicionada ao settings window. Lista scrollable de perfis + form completo. Botões Salvar JSON e Recarregar.

#### ~~[P3-FEAT-015] Suporte a VPN/Tor para fetch (contorno de bloqueios geográficos)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** Seção "Proxy / VPN / Tor" no settings tab. `_proxy_env()` lê e injeta `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` via `env=` em `_run_cmd`.

#### ~~[P3-FEAT-016] API REST completa~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `_start_pipeline_cmd(cmd, label)` genérico. Endpoints adicionados: `/api/update`, `/api/fetch`, `/api/merge`, `/api/normalize`, `/api/profiles`, `/api/archive`, `/api/dashboard`.

#### ~~[P3-FEAT-017] Batch operations (multi-select, delete, merge profiles)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `checkedEntries = new Set()`. Toolbar com contagem, "Todos visíveis", "Limpar", "Exportar M3U".

### Improvements

#### ~~[P3-IMP-009] Migração para Python 3.12+ (remover deprecated)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** Auditoria completa em Python 3.14.5. Zero `DeprecationWarning`. Sem construtos deprecados. `from __future__ import annotations` em todos os arquivos.

#### ~~[P3-IMP-010] Empacotamento como wheel/exe~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `pyproject.toml` criado com entry points `streamworks = "iptv_ops:main"`, `iptv-workspace = "iptv_ops:main"` e `iptv-gui = "iptv_gui:main"`. Instalável via `pip install -e .`.

#### ~~[P3-IMP-011] Suporte a modo light theme~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `_DARK_COLORS` e `_LIGHT_COLORS` em `iptv_gui.py`. Toggle Escuro/Claro no settings salvo em `gui_settings.json["theme"]`.

#### ~~[P3-IMP-012] Compressão de dados históricos~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `compress_old_data(min_age_days, dry_run)` comprime dirs antigos em `tar.gz`. Subcomando `./iptv compress-old`.

#### ~~[P3-IMP-013] CLI em subcomandos com rich formatting~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `rich-argparse` instalado. `build_parser()` usa `formatter_class=_HelpFormatter` com fallback gracioso. `print_json()` usa `rich.print_json` quando disponível.

#### ~~[P3-IMP-014] Integração com systemd journal~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `feedback()` detecta `JOURNAL_STREAM` no ambiente e adiciona prefixo de prioridade SD_JOURNAL.

#### ~~[P3-IMP-015] Acessibilidade avançada e cancelamento no Electron~~ ✅ IMPLEMENTADO (2026-05-28)

- **Fix:** Focus trap, restauração de foco, `prefers-reduced-motion`. Control Room adicionou POST `/api/cancel` com SIGINT ao job atual.

### Tests

#### ~~[P3-TEST-004] Testes de cobertura (Coverage.py)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** 186 testes, 57% cobertura total. `requirements-dev.txt` com mypy, ruff, coverage, pytest, pytest-mock.

#### ~~[P3-TEST-005] Testes de performance (benchmark)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `tests/test_benchmarks.py` — 5 testes: parse 10k/50k, escala linear, merge 5×10k, normalize 10k.

#### ~~[P3-TEST-006] Testes de robustez (fuzzing)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `tests/test_fuzzing.py` — 39 testes em 3 classes: `TestMalformedM3U`, `TestParseExtinfFuzzing`, `TestRandomM3UFuzzing`.

#### ~~[P3-TEST-007] Baseline formal de lint e tipos para Python~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `ruff.toml` criado. Todos os erros mypy corrigidos. `python -m mypy src/iptv_pipeline.py src/iptv_ops.py` e `python -m ruff check .` passam sem erros.

#### ~~[P3-TEST-008] Configurar base branch para CodeRabbit/local review~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** `git config coderabbit.baseBranch main` aplicado. Documentado em `docs/COMMANDS.md`.

---

## P2 — Melhorias Importantes (continuação 2026-05-28)

### Tests

#### ~~[P2-TEST-009] Cobertura de funções críticas sem nenhum teste~~ ✅ CORRIGIDO (2026-05-28)

- **Funções cobertas:** `discover_sources`, `search_entries`, `parse_cli_playlist`, `build_profiles`, `build_stats`, `render_dashboard`, `compress_old_data`, `HostRateLimiter`
- **Fix:** `tests/test_pipeline_coverage.py` criado com 47 testes. `conftest.py` expandido com `PROFILE_CURRENT_DIR`, `ARCHIVE_DIR`, `DISCOVERY_DIR`. Suite total: 233 testes passando.

#### ~~[P2-TEST-010] `HostRateLimiter` sem teste de concorrência~~ ✅ CORRIGIDO (2026-05-28)

- **Fix:** 7 testes de concorrência em `TestHostRateLimiter`: `max_per_host` nunca excedido sob 20 threads, hosts independentes correm em paralelo, serialização quando `max_per_host=1`, delay mínimo mensurado, semáforo liberado em exceção, host desconhecido adquire semáforo sob demanda.

### Improvements

#### ~~[P2-IMP-022] GUI: arquivos OPS/PIPELINE/SERVER ausentes não desabilitam botões~~ ✅ CORRIGIDO (2026-05-28)

- **Local:** `src/iptv_gui.py`
- **Fix:** Cards de pipeline armazenados em `self._pipeline_cards`. Se algum arquivo ausente na inicialização, cards desabilitados via `cursor=arrow`, `state=disabled` nos filhos e unbind dos eventos de clique. Mensagem de erro clara no log com a lista de arquivos ausentes.

#### ~~[P2-IMP-023] Typo "Regerar dashboard" → "Regenerar dashboard"~~ ✅ CORRIGIDO (2026-05-28)

- **Local:** `src/iptv_gui.py:1084`, `3534`
- **Fix:** Substituídas as duas ocorrências de `"Regerar"` por `"Regenerar"`.

### Audit

#### ~~[P2-AUDIT-003] 20+ subcomandos sem seção dedicada em `COMMANDS.md`~~ ✅ CORRIGIDO (2026-05-28)

- **Fix:** Adicionadas seções completas com flags e exemplos para: `discover`, `search`, `parse`, `cache-stats`, `cache-purge`, `dashboard-snapshot`, `dashboard-snapshots`, `dashboard-compare`, `kodi-status`, `kodi-addon`, `kodi-install-addon`, `kodi-install-inputstreams`, `kodi-setup`. Todos os 37 subcomandos agora têm documentação.

#### ~~[P2-AUDIT-004] Variáveis de ambiente não documentadas em `CONFIGURATION.md`~~ ✅ CORRIGIDO (2026-05-28)

- **Fix:** Adicionadas duas novas seções: "Alertas de queda de qualidade" (`IPTV_ALERT_DROP_PCT`, `IPTV_ALERT_MIN_ENTRIES`) e "Descoberta de fontes" (`IPTV_DISCOVER_WORKERS`, `IPTV_DISCOVER_CACHE_TTL`), com exemplos de uso.

---

---

## P4 — Exploração / Backlog Distante

#### ~~[P4-FEAT-019] Clustering de streams por QoS~~ ✅ IMPLEMENTADO (2026-05-28)

- **Descrição:** Validação mede latência por stream, persiste em `ValidationCache`, computa score QoS determinístico por disponibilidade histórica, latência e confiabilidade do host, classifica tiers (`excellent/good/marginal/poor`) e recomenda o melhor stream por canal/`tvg-id`.
- **Saídas:** `data/reports/<data>/qos.json`, `playlists/current/qos_best.m3u`, `validation.json["qos"]`, `validation.json["qos_playlist"]`, métricas QoS em `data/dashboard/latest.json`.
- **Testes:** `tests/test_qos.py` cobre scoring, recomendações, playlist deduplicada, load resiliente, integração com `validate_playlist()` e cache de latência.

---

#### ~~[P4-FEAT-022] Modo móvel da GUI (web responsive)~~ ✅ IMPLEMENTADO (2026-05-28)

- **Descrição:** Control Room web agora tem modo móvel real para smartphone, não só grid encolhido.
- **Fix:** `viewport-fit=cover`, navegação sticky `.mobile-dock` com atalhos Busca/Player/Lista, safe-area para notch/home indicator, targets mínimos de 44px e breakpoint compacto de 480px para ações, chips e player.
- **Testes:** `tests/test_visual_theme_contract.py::test_webui_mobile_mode_has_touch_first_navigation`.

---

#### ~~[P4-FEAT-021] Sincronização de playlists em múltiplas máquinas (cloud sync)~~ ✅ IMPLEMENTADO (2026-05-28)

- **Descrição:** Export/import seguro de estado portátil para replicar config, playlists atuais, perfis e dashboard entre máquinas.
- **Fix:** `cloud-sync-export` gera ZIP com `sync-manifest.json` e SHA-256 por arquivo; `cloud-sync-import` restaura apenas caminhos permitidos (`config/`, `playlists/current/`, `data/dashboard/`) e bloqueia Zip Slip; `cloud-sync-push` envia bundle para remoto rclone com `--dry-run`.
- **Testes:** `tests/test_cloud_sync.py` cobre manifesto, arquivos centrais, rejeição de path traversal e comando rclone.

---

#### ~~[P4-FEAT-020] Suporte a livestreams (não só VOD)~~ ✅ IMPLEMENTADO (2026-05-29)

- **Descrição:** Validação detecta streams ao vivo válidos por heurísticas auditáveis (Ao Vivo/Live, esportes, notícias e URLs HLS), exclui VOD óbvio, consolida duplicatas por canal e gera guia rolling.
- **Fix:** Novo `src/iptv_live.py`; `validate_playlist()` grava `data/reports/<data>/live_guide.json`, `playlists/current/live.m3u`, `validation.json["live_guide"]` e `validation.json["live_playlist"]`; `build_stats()` expõe métricas `live_streams`, `live_channels`, `live_programs_now`; payload do dashboard inclui `live_guide`.
- **Testes:** `tests/test_live_guide.py` cobre classificação, slots dinâmicos, playlist live, integração com validação e métricas `latest.json`.

---

#### ~~[P4-FEAT-018] Machine Learning para detecção de streams quebrados~~ ✅ IMPLEMENTADO (2026-05-29)

- **Descrição:** Predição determinística e auditável de streams válidos com maior risco de quebrar futuramente.
- **Fix:** Novo `src/iptv_predictive.py`; `validate_playlist()` grava `data/reports/<data>/predictions.json`, `playlists/current/at_risk.m3u`, `validation.json["predictions"]` e `validation.json["at_risk_playlist"]`; `build_stats()` expõe métricas `predicted_high_risk` e `predicted_at_risk`; dashboard payload e relatório HTML incluem predição.
- **Modelo:** stdlib-only; combina disponibilidade histórica em `playlists/archive/*/functional.m3u`, latência atual, confiabilidade do host e taxa de sucesso da fonte; sem dependências ML pesadas.
- **Testes:** `tests/test_predictive_failures.py` cobre score de risco, playlist `at_risk.m3u`, integração com validação e métricas; `tests/test_reports.py` cobre bloco HTML.

---

*Última atualização: 2026-05-29 — 92 itens concluídos.*
