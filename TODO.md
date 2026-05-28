# TODO.md — IPTV Workspace

Roadmap estruturado por prioridade (P0 → P4) e dificuldade. Os itens são organizados em categorias:

- **Features** — novas funcionalidades
- **Bugs** — defeitos conhecidos ou potenciais
- **Tests** — testes unitários, integração, e2e
- **Improvements** — refatoração, performance, qualidade de código
- **Audit** — segurança, code review, cobertura

**Workflow:** P0 bloqueadores críticos → P1 funcionalidades essenciais → P2 melhorias → P3 nice-to-have → P4 exploração futura.

---

## P0 — Bloqueadores Críticos

### Bugs

#### ~~[P0-BUG-005] `NameError: name 'ET' is not defined` em `parse_xspf`~~ ✅ CORRIGIDO (2026-05-02)

- **Fix:** `import xml.etree.ElementTree as ET` estava ausente em `iptv_pipeline.py`. Adicionado na posição correta (alfabética, antes dos `from` imports). Função `parse_xspf` já estava implementada mas dependia do import ausente, causando falha em todo `merge_playlists` ao encontrar fontes XSPF.

#### ~~[P0-BUG-001] Race condition em validação paralela com lock file~~ ✅ CORRIGIDO

- **Fix:** `run_full_validation()` em `iptv_ops.py` — adicionado PID file dentro do lock dir. Se o processo morrer abruptamente, o próximo run detecta stale lock via `os.kill(pid, 0)`, remove automaticamente e prossegue.

#### ~~[P0-BUG-002] Download de M3U com charset não-UTF8 causa corrupção silenciosa~~ ✅ CORRIGIDO

- **Fix:** `read_lines()` agora tenta `utf-8-sig → utf-8 → latin-1` antes de usar `errors="replace"`. `http_text()` agora lê o charset do `Content-Type` header e tenta múltiplos encodings antes de substituir caracteres.

#### ~~[P0-BUG-003] Timeout em `fetch_one_source()` não libera conexões~~ ✅ CORRIGIDO

- **Fix:** `fetch_one_source()` em `iptv_pipeline.py` — contagem de linhas do arquivo baixado agora usa `with target.open(...) as fh:` para garantir que o file descriptor é fechado mesmo em erro.

#### ~~[P0-BUG-004] GUI congela ao rodar validações longas (sem worker thread)~~ ✅ CORRIGIDO

- **Fix:** `_tick_queue()` em `iptv_gui.py` — substituído `while True` por loop limitado a 40 mensagens por tick (`_TICK_BATCH = 40`). O event loop do Tk continua responsivo mesmo com output intenso; `_refresh_status()` movido para após o loop e só chamado quando há `done`.

### Features Críticas

#### ~~[P0-FEAT-001] Suporte a autenticação de fontes (Basic Auth, Bearer tokens)~~ ✅ IMPLEMENTADO

- **Descrição:** Alguns feeds M3U exigem autenticação. Pipeline ignora completamente Basic Auth ou Bearer tokens em URLs.
- **Dificuldade:** Média
- **Exemplos:** Fontes privadas com `http://user:pass@host/playlist.m3u`
- **Solução:** Parse credenciais de URL, passe em headers HTTP ou urllib2 auth handlers
- **Notas:** Considerar ofuscar senhas em logs

### Audit Crítica — Revisão completa 2026-05-27

#### ~~[P0-AUDIT-004] Control Room serve arquivos internos do repositório inteiro~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Crítica
- **Categoria:** Segurança / exposição local / CORS
- **Local:** `src/control_room_server.py` (`STATIC_ROOTS` inclui `ROOT`; `resolve_static()` aceita qualquer arquivo dentro dele)
- **Problema:** O servidor local em `127.0.0.1:8472` pode servir arquivos como `config/sources.txt`, docs internas, snapshots, playlists e outros artefatos do workspace. As respostas usam `Access-Control-Allow-Origin: *`, então uma página maliciosa aberta no navegador pode tentar ler esses arquivos via localhost enquanto o Control Room estiver ativo.
- **Impacto:** Vazamento de configuração local, URLs privadas, estrutura do workspace e dados operacionais. Se no futuro houver tokens nos arquivos de config, o impacto sobe para vazamento de credenciais.
- **Correção proposta:** Restringir static serving a `data/dashboard/` e rotas explicitamente públicas de playlist. Bloquear `config/`, `.git/`, docs internas, dotfiles e qualquer arquivo fora de uma allowlist. Adicionar testes para traversal, arquivos bloqueados e arquivos permitidos.
- **Critério de aceite:** `GET /config/sources.txt`, `GET /.git/config` e caminhos equivalentes retornam 403/404; dashboard e playlists públicas continuam funcionando.
- **Fix:** `resolve_static()` agora usa aliases públicos explícitos para `data/dashboard/` e `playlists/current/`; `ROOT` deixou de ser raiz estática. Teste cobre bloqueio de `config/sources.txt`.

#### ~~[P0-AUDIT-005] APIs com side effects sem autenticação nem verificação de Origin~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Crítica
- **Categoria:** Segurança / CSRF local / controle de processo
- **Local:** `src/control_room_server.py` (`do_POST`, `send_cors_headers`, endpoints `/api/play`, `/api/kodi/*`, `/api/validate`)
- **Problema:** Qualquer site pode enviar POSTs para o servidor local se ele estiver rodando. Os endpoints disparam mpv, Kodi, instalação de addons e validação de playlist sem token por sessão, sem checagem de `Origin` e com CORS amplo.
- **Impacto:** Execução não autorizada de ações locais, consumo de CPU/rede, alteração de estado do Kodi, abertura de player e início de validações longas.
- **Correção proposta:** Gerar token aleatório por sessão do servidor e exigir `X-IPTV-Control-Token` em todos os endpoints mutáveis. Validar `Origin`/`Referer` quando presente, rejeitar `Host` inesperado e limitar métodos/headers CORS. Considerar separar modo read-only do modo operador.
- **Critério de aceite:** POST sem token falha com 401/403; UI legítima injeta/usa token; testes cobrem endpoints mutáveis protegidos.
- **Fix:** Control Room gera/recebe `IPTV_CONTROL_TOKEN`, exige header/cookie em endpoints mutáveis, restringe CORS a origens locais e rejeita `Host` não-local. Electron injeta o token via preload; dashboard usa cookie SameSite=Lax.

#### ~~[P0-AUDIT-006] `/api/logo-proxy` funciona como proxy arbitrário/SSRF~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Crítica
- **Categoria:** Segurança / SSRF / rede local
- **Local:** `src/control_room_server.py` (`_logo_proxy_response`)
- **Problema:** O endpoint aceita qualquer URL `http/https`, faz `urlopen()` e devolve o conteúdo com CORS. Não há validação contra o catálogo, bloqueio de IP privado/loopback/link-local, limite de tamanho ou validação rígida de imagem.
- **Impacto:** Um site externo pode usar o Control Room como proxy para alcançar recursos internos da rede local ou endpoints locais HTTP, além de forçar downloads grandes.
- **Correção proposta:** Aceitar apenas logos presentes no catálogo carregado, resolver DNS e bloquear IPs privados/loopback/link-local/multicast, limitar bytes lidos, exigir `Content-Type: image/*`, aplicar timeout curto e cache seguro.
- **Critério de aceite:** URLs fora do catálogo e URLs para `127.0.0.1`, `localhost`, RFC1918 e link-local são bloqueadas; logos válidos continuam renderizando.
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

- **Fix:** `write_systemd_user_unit()` verifica se o timer ficou ativo após `enable --now`. Se não, detecta se o daemon do usuário está rodando. Se `systemd --user status` falhar, emite alerta com instrução `loginctl enable-linger <user>`. Resultado retornado inclui campo `warnings` com todos os avisos. Cada warning é emitido via `feedback(level="warn")`.

#### ~~[P1-BUG-009] Dashboard `latest.json` fica desatualizado após erro no pipeline~~ ✅ CORRIGIDO

- **Fix:** `run_full_validation()` em `iptv_ops.py` detecta se `render_dashboard` foi executado. Se qualquer etapa anterior falhar, o bloco `except` chama `render_dashboard(build_stats())` com o estado parcial disponível, garantindo que `latest.json` sempre reflete a última execução (mesmo incompleta).

### Audit Grave — Revisão completa 2026-05-27

#### ~~[P1-AUDIT-007] Hardening do Electron: `webSecurity=false`, `bypassCSP` e URLs externas sem allowlist~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Alta
- **Categoria:** Segurança / Electron
- **Local:** `app/src/main/index.ts` (`protocol.registerSchemesAsPrivileged`, `setupIptvProtocol`, `BrowserWindow.webPreferences`, `shell.openExternal`)
- **Problema:** O app desativa `webSecurity`, registra o protocolo `iptv://` com `bypassCSP`, faz `net.fetch()` para URL recebida do renderer e abre URLs externas sem allowlist centralizada.
- **Impacto:** Aumenta a superfície de XSS, bypass de política de conteúdo, acesso indevido a protocolos inesperados e abuso de `shell.openExternal`.
- **Correção proposta:** Reativar `webSecurity`, remover `bypassCSP` salvo necessidade comprovada, definir CSP real, aceitar apenas `http/https` no protocolo customizado, bloquear `file:`, `javascript:`, `data:` e validar toda chamada a `shell.openExternal`.
- **Critério de aceite:** Typecheck/build passam; reprodução HLS continua; testes cobrem bloqueio de esquemas perigosos e configuração segura da janela.
- **Fix:** `webSecurity` voltou a `true`, `bypassCSP` foi removido, CSP do renderer foi endurecida, `iptv://` aceita apenas upstream `http/https`, `shell.openExternal` passa por allowlist e mpv bloqueia esquemas perigosos.

#### ~~[P1-AUDIT-008] HLS proxy lê upstream inteiro em memória~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Alta
- **Categoria:** Performance / confiabilidade de playback
- **Local:** `src/control_room_server.py` (`hls_proxy_response`)
- **Problema:** O proxy usa `response.read()` para qualquer resposta. Em streams live ou MPEG-TS contínuos, isso pode aguardar até timeout, consumir memória e atrasar playback.
- **Impacto:** Travamentos no player, alto consumo de memória, timeouts falsos e baixa confiabilidade em canais live.
- **Correção proposta:** Fazer streaming por chunks para segmentos/binários. Ler inteiro apenas manifests pequenos (`.m3u8`/`#EXTM3U`) com limite explícito de bytes. Preservar `Range`, `Content-Range` e desconexões normais do cliente.
- **Critério de aceite:** Segmentos são encaminhados incrementalmente; manifests continuam reescritos; testes cobrem resposta grande e disconnect do cliente.
- **Fix:** Segmentos/binários agora são encaminhados em chunks (`IPTV_HLS_PROXY_CHUNK_SIZE`), manifests têm limite (`IPTV_HLS_PROXY_MANIFEST_LIMIT`) e os headers `Range`/`Content-Range` continuam preservados.

#### ~~[P1-AUDIT-009] Atualizar dependências dev/build do Electron com vulnerabilidades conhecidas~~ ✅ IMPLEMENTADO (2026-05-27)

- **Severidade:** Alta
- **Categoria:** Supply chain / runtime desktop / build
- **Local:** `app/package.json`, `app/package-lock.json`
- **Evidência:** `npm audit` reportou 11 vulnerabilidades totais em dev/build: 7 high, 3 moderate, 1 low. `npm audit --omit=dev` está limpo.
- **Pacotes afetados:** `electron`, `electron-builder`, `electron-vite`, `vite`, `tar` e transitivas.
- **Impacto:** Risco no runtime Electron e no empacotamento, especialmente se o app for distribuído fora da máquina local.
- **Correção proposta:** Planejar upgrade major controlado de Electron/electron-builder/electron-vite/Vite, revisar breaking changes, rebuildar, rodar typecheck/build e smoke test do app.
- **Critério de aceite:** `npm audit` sem high/moderate relevantes; `npm run typecheck` e `npm run build` passam; app abre e reproduz streams.
- **Fix:** Atualizados `electron` 42.3.0, `electron-builder` 26.8.1, `electron-vite` 5.0.0, `vite` 7.3.3, `@vitejs/plugin-react` 5.2.0 e adjacentes. `npm audit` ficou zerado e `typecheck/build` passaram.

### Features Essenciais

#### ~~[P1-FEAT-002] Caching de validações por stream~~ ✅ IMPLEMENTADO

- **Descrição:** Validação re-testa streams já testados 10 vezes. Com 10k streams, é desperdício. Implementar cache TTL (24h por padrão).
- **Dificuldade:** Média
- **Solução:** Cache em SQLite com (url, timestamp, status, latency). `validate_playlist()` consulta cache primeiro, só testa se TTL expirou.
- **Benefício:** 50-70% mais rápido em runs subsequentes

#### ~~[P1-FEAT-003] Rate limiting inteligente durante fetch/validate~~ ✅ IMPLEMENTADO

- **Descrição:** Alguns servidores dropp conexões se recebem muitos requests em paralelo. Implementar backoff exponencial e per-host concurrency limits.
- **Dificuldade:** Difícil
- **Solução:** Rastrear per-host `requests_in_flight`, respeitarminWaitBetweenRequests por host, rejeitar se 429 (Too Many Requests)

#### ~~[P1-FEAT-004] Suporte a playlist em formatos além de M3U (XSPF, PLS, JSON)~~ ✅ IMPLEMENTADO

- **Fix:** `detect_playlist_format()` detecta formato por extensão e primeiras linhas (XML `<` → XSPF, `[playlist]` → PLS, demais → M3U). `parse_xspf()` usa `xml.etree.ElementTree` com suporte a namespace. `parse_pls()` usa `configparser`. `parse_playlist_file()` vira dispatcher; M3U vai para `_parse_m3u_file()`. Todos os formatos convertem para `Entry` uniforme.

#### ~~[P1-FEAT-005] Geração de relatório HTML visual (não só JSON/CSV)~~ ✅ IMPLEMENTADO

- **Fix:** `render_validation_report_html(report, report_dir)` em `iptv_pipeline.py` gera `report_dir/report.html` com tema dark (#0b0e14/#ff9557). Inclui cards de métricas, tabela de ranking por fonte com barras de sucesso coloridas, top causas de falha com barras de porcentagem e amostras de URLs inválidas. Escapa todo conteúdo com `html.escape()`. Chamado automaticamente ao final de `validate_playlist()`. Subcomando `report-html --date --open` em `iptv_ops.py` abre o relatório no browser.

#### ~~[P1-FEAT-006] Alertas ao encontrar streams quebrados em massa~~ ✅ IMPLEMENTADO

- **Fix:** `_compute_validation_baseline()` chamada ao final de `validate_playlist()`. Compara taxa de sucesso atual com média dos últimos 7 dias (`data/reports/`). Se queda ≥ 30pp (configurável via `IPTV_ALERT_DROP_PCT`), emite `feedback(level="error")` com delta e baseline. Para volumes < 50 streams (`IPTV_ALERT_MIN_ENTRIES`), alerta é suprimido. Também alerta por fonte com queda acima de 1.5× o threshold.

### Tests

#### ~~[P1-TEST-001] Testes unitários para `parse_extinf()`~~ ✅ IMPLEMENTADO

- **Fix:** `tests/test_parse_extinf.py` — 36 testes cobrindo `parse_extinf()`, `parse_playlist_file()` e `render_extinf()`. Casos: ordem de attrs, aspas simples vs duplas, Unicode, BOM, vírgulas no título, linha vazia, title fallback, EXTVLCOPT, escape de aspas em attrs. Todos passando.

#### ~~[P1-TEST-002] Testes para `validate_playlist()` com mock HTTP~~ ✅ IMPLEMENTADO

- **Fix:** `tests/test_validate_pipeline.py` — 19 testes com `validate_stream` mockado. Cobre: sucesso total, falhas parciais, limite, outputs (functional.m3u, validation.json, ranking.csv), cache hit/miss, escrita de resultados no cache, exceção em validate_stream, fallback para master.m3u.

#### ~~[P1-TEST-003] Testes de integração: fetch → merge → normalize → validate~~ ✅ IMPLEMENTADO

- **Fix:** `tests/test_integration.py` — 19 testes cobrindo merge_playlists (8), normalize_playlist (8) e pipeline completo (3). Cobre dedup, filtros, sort, outputs JSON/CSV, edge cases (dir vazio, ausência de arquivo).

---

## P2 — Melhorias Importantes

### Features

#### ~~[P2-FEAT-007] Suporte a múltiplos perfis de teste (rápido, moderado, completo)~~ ✅ IMPLEMENTADO

- **Fix:** `VALIDATION_PRESETS` em `iptv_pipeline.py` define quatro presets: `fast` (64w/5s), `moderate` (32w/15s), `thorough` (16w/30s), `overnight` (8w/60s). Argumento `--preset` adicionado ao subcomando `validate` em ambos `iptv_pipeline.py` e `iptv_ops.py`; sobrescreve `--workers`/`--timeout` se especificado. GUI já tinha presets com detecção de hardware (Econômico → Overnight).

#### ~~[P2-FEAT-008] Histórico de validações comparáveis~~ ✅ IMPLEMENTADO

- **Fix:** `compare_validations(date_a, date_b)` em `iptv_pipeline.py` carrega dois `validation.json`, computa deltas globais (taxa de sucesso, válidos, inválidos, total), diff por fonte com status (improved/regressed/stable/new/removed), salva `compare_{a}_vs_{b}.json` no diretório da data mais recente. Subcomandos `compare --date-a --date-b` em `iptv_pipeline.py` e `iptv_ops.py`. 18 testes em `tests/test_reports.py`.

#### ~~[P2-FEAT-014] Perfis "Kodi Ready" e "Brasil - TV Aberta"~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** Adicionados dois perfis em `config/profiles.json`: `kodi-ready` (máx 500 canais brasileiros validados, ideal para Kodi) e `brasil-abertos` (TV aberta: Globo, SBT, Record, Band, máx 300).

#### ~~[P2-FEAT-009] Suporte a Kodi via UPNP/DLNA (além de local filesystem)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Playlist pode ficar em NAS/servidor remoto ao invés de só local.
- **Dificuldade:** Difícil
- **Requisitos:** UPNP/DLNA client, SMB/NFS mounting
- **Fix:** `kodi-addon`, `kodi-setup` e `kodi-install-addon` aceitam `--url` para playlists remotas `http/https/smb/nfs/upnp` e `--remote --control-room-url` para apontar o Kodi à playlist pública servida pelo Control Room. `setup_kodi_addon()` grava `m3uPathType=1`/`m3uUrl` em modo remoto e mantém `m3uPathType=0` para arquivo local. `sources.xml` recebe a raiz remota para NAS/UPnP. Documentação atualizada em `docs/KODI.md` e `docs/COMMANDS.md`; testes cobrem local, SMB remoto, Control Room remoto e rejeição de esquema inseguro.

#### ~~[P2-FEAT-010] Player integrado no web dashboard (sem mpv externo)~~ ✅ IMPLEMENTADO (2026-05-04)

- **Fix:** Player browser agora é o destino principal. Clicar em um canal dispara autoplay imediato via HLS.js + relay `/hls-proxy` local (evita CORS). Spinner de loading durante conexão. Quando proxy disponível, tenta HLS.js para todos os streams (proxy detecta se é HLS e faz rewrite do manifest, ou encaminha stream direto). Fallback em cascata: HLS.js → video nativo → mensagem para usar mpv. mpv continua disponível como opção secundária. Botões reorganizados: "Assistir" é primário, "Abrir em mpv" é secundário. Autoplay só ocorre após interação explícita do usuário (flag `_userSelectedChannel`), evitando play indesejado no carregamento da página.

#### ~~[P2-FEAT-011] Export de playlists com subcódigos de região/idioma~~ ✅ IMPLEMENTADO

- **Fix:** `profile_matches()` agora suporta `languages` (filtra por `tvg-language`) e `regions` (filtra por `tvg-country`) em perfis. Matching case-insensitive e parcial (ex: "Portuguese" bate "Portuguese (Brazil)"). Perfis existentes não são afetados. Para criar `pt-br-sports.m3u` basta adicionar `{"slug":"pt-br-sports","languages":["portuguese"],"regions":["br"],"include":["sport","futebol"]}` em `config/profiles.json`. 21 testes em `tests/test_profiles.py`.

### Improvements

#### ~~[P2-IMP-001] Type hints completos em todo o código~~ ✅ IMPLEMENTADO

- **Fix:** Todas as funções públicas e privadas em `iptv_pipeline.py` e `iptv_ops.py` anotadas. Gaps encontrados via AST: `_build_urllib_opener() -> OpenerDirector | None`, `read_json_file(default: Any) -> Any`, `HostRateLimiter.borrow() -> AbstractContextManager[None]`, `run_stage(action: Callable) -> Any`, `_cmd_report_html(args: Namespace) -> dict`. `iptv_gui.py` e `control_room_server.py` usam tipagem implícita — complexidade/risco maior de refatoração vs. benefício.

#### ~~[P2-IMP-002] Logging estruturado ao invés de print() disperso~~ ✅ IMPLEMENTADO

- **Fix:** `feedback(message, level)` em `iptv_pipeline.py` é o canal único de logging para stderr (formato `[level] message`). Todos os `print(..., file=sys.stderr)` remanescentes em `fetch_sources()` e `validate_playlist()` foram convertidos para `feedback()`. `print()` restantes em `iptv_ops.py` são saída intencional do CLI para stdout (não logging).

#### ~~[P2-IMP-003] Remover duplicação de código em iptv_ops.py e iptv_pipeline.py~~ ✅ IMPLEMENTADO

- **Fix:** `read_json_file()` removida de `iptv_ops.py` (onde era duplicata local). `iptv_ops.py` agora importa `read_json_file` de `iptv_pipeline`.

#### ~~[P2-IMP-009] Remover código morto `_proxy_env_args()`~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** Função `_proxy_env_args()` em `iptv_pipeline.py` retornava sempre `[]` (dead code). Removida. curl já lê as variáveis de ambiente `HTTP_PROXY`/`HTTPS_PROXY` automaticamente.

#### ~~[P2-IMP-010] Adicionar `--no-cache` ao subparser `validate` em `iptv_pipeline.py`~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** O subparser `validate` de `iptv_pipeline.py` não tinha a flag `--no-cache`, embora `iptv_ops.py` já a tivesse. Adicionada e conectada a `use_cache=not args.no_cache` na chamada de `validate_playlist`.

#### ~~[P2-IMP-011] `full-validation` — suporte a `--preset` e defaults mais equilibrados~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** `full-validation` agora aceita `--preset fast|moderate|thorough|overnight` que sobrescreve workers/timeout. Default mudou de 8w/12s para 16w/15s (equivalente a um preset "moderate-light"). `run_full_validation()` recebe `preset: str | None`.

#### ~~[P2-IMP-012] `update` — default workers corrigido para 32~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** Subparser `update` em `iptv_ops.py` usava default de 16 workers, inconsistente com o default de 32 de `fetch_sources`. Corrigido para 32.

#### ~~[P2-IMP-013] UI — acentuação e ranking de fontes melhorado~~ ✅ IMPLEMENTADO (2026-05-02)

- **Fix:** `index.html` template corrigido com acentuação completa ("ingestão", "únicas", "rápido", "última validação", "Válidas", "Inválidas", "Últimos downloads"). Tabela de ranking agora tem coluna "Taxa %" com cor semântica (verde ≥70%, laranja ≥40%, vermelho <40%). Fetch table agora ordenada por linhas (maior volume no topo). Adicionados atalhos de busca: Música, Record, SBT.

#### ~~[P2-IMP-004] Refatoração do GUI em componentes menores~~ ✅ IMPLEMENTADO (2026-05-27)

- **Fix:** Extraída classe `_WorkerMixin` (antes de `IptvGUI`) com métodos `_log`, `_clear_log`, `_run_cmd`, `_cancel_worker`, `_tick_queue` + constante `_TICK_BATCH`. `IptvGUI` herda de `_WorkerMixin`. Zero mudança de comportamento — 186 testes passam.

#### ~~[P2-IMP-005] Documentação de funções com docstrings~~ ✅ IMPLEMENTADO (2026-05-04)

- **Fix:** Docstrings adicionadas nas funções públicas de `iptv_pipeline.py`: pipeline (discover, fetch, merge, normalize, validate, build_profiles, build_stats, archive, daily), parsers (parse_extinf, render_extinf, parse_playlist_file, write_playlist), utilitários (feedback, slugify, read_lines, read_json_file, http_text, download_file, ensure_parent), métodos de classe (ValidationCache.get/set/purge_expired/stats, HostRateLimiter.borrow), e auxiliares (entries_to_cards, profile_matches, entry_host, iter_playlist_files, resolve_profile_input). Cobertura: 45/66 (68%) — restantes são funções CLI internas (build_parser, main), loaders com nome autoexplicativo (load_filters, today_str…) e lambdas auxiliares (esc, pct).

#### ~~[P2-IMP-006] Performance profiling de `discover_sources()`~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Identificar bottlenecks (crawl, regex parsing, I/O) e otimizar.
- **Dificuldade:** Média
- **Ferramentas:** `cProfile`, `line_profiler`
- **Alvo:** <2 min para descobrimento com 10 seeds
- **Fix:** `tools/profile_discover.py` — script standalone com cProfile, gera relatório de texto (top N funções por tempo cumulativo) e .prof binário (abrível com `snakeviz`). `python3 src/iptv_pipeline.py discover --profile FILE.prof` adiciona flag ao subcomando e salva dump binário cProfile. Bottlenecks documentados: (1) `http_text()` bloqueante por seed — já paralelizado, otimizar via workers/cache; (2) `DISCOVERY_RE.finditer()` em HTML grande — regex global já compilada, mitigar limitando bytes lidos; (3) `urlparse` loop em hrefs — baixo impacto; (4) cache I/O local — negligível em SSD.

#### ~~[P2-IMP-016] Reduzir uso de memória do pipeline para bibliotecas grandes~~ ✅ IMPLEMENTADO (2026-05-27)

- **Origem:** Auditoria 2026-05-27
- **Descrição:** `read_lines()`, `merge_playlists()` e `validate_playlist()` ainda carregam grandes listas/arquivos inteiros em memória. O workspace atual já tem múltiplos GB em `data/` e `playlists/`, então o design atual limita escala.
- **Dificuldade:** Difícil
- **Solução:** Migrar parsers M3U para streaming real, escrever saídas incrementalmente quando possível, usar executor com fila bounded, agregar relatórios sem reter todos os resultados e medir memória com fixtures de 100k/500k entradas.
- **Critério de aceite:** Benchmark documentado com pico de memória reduzido; testes existentes passam; validação de lista grande não cria todos os futures de uma vez.
- **Fix:** `iter_text_lines()` substitui o caminho `read_bytes()` para leitura textual; parsing M3U em `merge_playlists()`, `normalize_playlist()` e `validate_playlist()` usa iteradores para evitar lista intermediária completa. `validate_playlist()` deixou de submeter todos os testes ativos de uma vez e agora usa janela bounded (`max_inflight = workers * IPTV_VALIDATION_INFLIGHT_FACTOR`, padrão 4), registrada no relatório. Teste cobre `max_inflight` limitado e regressões de integração continuam passando.

#### ~~[P2-IMP-017] Centralizar contrato de presets entre pipeline, Control Room e Electron~~ ✅ IMPLEMENTADO (2026-05-27)

- **Origem:** Auditoria 2026-05-27
- **Descrição:** `iptv_pipeline.py` suporta `fast/turbo/max/moderate/thorough/overnight`, o Control Room aceita apenas quatro presets e a UI Electron mostra três.
- **Dificuldade:** Média
- **Solução:** Expor `VALIDATION_PRESETS` via endpoint `/api/presets` ou arquivo JSON compartilhado. UIs devem renderizar presets a partir desse contrato, não hardcode.
- **Critério de aceite:** Todos os presets disponíveis no backend aparecem corretamente nas UIs; seleção inválida é rejeitada de forma consistente.
- **Fix:** `src/control_room_server.py` agora importa `VALIDATION_PRESETS`, expõe `/api/presets` e valida `/api/validate` contra o mesmo contrato do pipeline. Electron consome `fetchValidationPresets()` em `StatusOverview.tsx` e renderiza todos os presets retornados pelo backend. Testes cobrem payload compartilhado e regressão da UI.

#### ~~[P2-IMP-018] Corrigir decodificação de charset no caminho `curl` de `http_text()`~~ ✅ IMPLEMENTADO (2026-05-27)

- **Origem:** Auditoria 2026-05-27
- **Descrição:** O docstring promete detecção de charset, mas o caminho principal com `curl` usa `text=True`, dependendo da locale do processo. Conteúdo Latin-1 ou charset declarado pode quebrar descoberta/crawl.
- **Dificuldade:** Média
- **Solução:** Capturar bytes no caminho `curl`, obter headers separadamente ou migrar para urllib quando charset importar, e aplicar a mesma ordem de decode (`utf-8-sig`, charset declarado, `utf-8`, `latin-1`, replace).
- **Critério de aceite:** Teste com payload Latin-1 e `Content-Type` com charset passa; descoberta não corrompe texto acentuado.
- **Fix:** `http_text()` captura `curl` como bytes, grava headers em arquivo temporário via `-D`, extrai o último `Content-Type` após redirects e decodifica por charset declarado com fallback `utf-8-sig → utf-8 → latin-1`. Testes cobrem ISO-8859-1 declarado e fallback Latin-1 sem header.

#### ~~[P2-IMP-019] Limpar artefatos gerados versionados~~ ✅ IMPLEMENTADO (2026-05-27)

- **Origem:** Auditoria 2026-05-27
- **Descrição:** `app/out/*`, `app/tsconfig.web.tsbuildinfo` e `ruvector.db` aparecem em `git ls-files`, apesar de `app/out/` estar no `.gitignore`.
- **Dificuldade:** Fácil
- **Solução:** Decidir se cada arquivo é fonte ou artefato. Provável ação: remover `app/out` e `tsconfig.web.tsbuildinfo` do índice, manter build reproduzível via `npm run build`, e documentar/remover `ruvector.db` se for cache local.
- **Critério de aceite:** `git ls-files` não contém artefatos gerados desnecessários; `npm run build` recria `app/out`; documentação explica qualquer DB versionado remanescente.
- **Fix:** `app/out/`, `*.tsbuildinfo` e `ruvector.db` foram removidos do índice e adicionados ao `.gitignore`. `README.md` e `docs/PROJECT_MAP.md` documentam que `app/out/` é build reproduzível, `*.tsbuildinfo` é cache do TypeScript e `ruvector.db` é cache binário local de indexação/análise. Teste `test_repo_hygiene.py` impede regressão via `git ls-files`.

#### ~~[P2-IMP-020] Unificar interfaces no padrão visual Electron dark/neon/glassmorphism~~ ✅ IMPLEMENTADO (2026-05-27)

- **Origem:** Decisão de produto 2026-05-27
- **Descrição:** O Electron passa a ser o norte visual do projeto: dark mode profundo, neon violet/emerald, glassmorphism, glow controlado e composição premium. O dashboard web e a GUI Tk devem convergir para esse padrão em vez da paleta âmbar anterior.
- **Dificuldade:** Média
- **Solução:** Atualizar tokens do dashboard web (`src/webui/styles.css`), componentes gerados por `render_validation_report_html()` e GUI Tk para usar a linguagem visual do Electron. Manter densidade operacional e legibilidade como restrição principal.
- **Critério de aceite:** Dashboard web, Electron e GUI parecem partes do mesmo produto; cores âmbar deixam de ser padrão primário; foco, contraste e estados de erro continuam acessíveis.
- **Fix:** `src/webui/styles.css`, `src/iptv_gui.py` e `render_validation_report_html()` agora usam base `#07070d`, acento violeta `#a78bfa`, sucesso emerald `#34d399`, falha rose `#fb7185`, superfícies translúcidas e blur/glass. Teste visual garante remoção da paleta âmbar primária legada.

#### ~~[P2-IMP-007] Suporte a proxy HTTP em variável de ambiente~~ ✅ IMPLEMENTADO

- **Fix:** `_build_urllib_opener()` constrói um `urllib.request.ProxyHandler` com `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` quando configurados. `http_text()` e `download_file()` usam o opener customizado. curl já lê essas variáveis automaticamente do ambiente. Sem proxy configurado, comportamento idêntico ao anterior.

#### ~~[P2-IMP-008] Melhorias de UX na GUI (atalhos de teclado)~~ ✅ IMPLEMENTADO (2026-05-04)

- **Fix:** Novos atalhos em `iptv_gui.py`: F1 (dialog de ajuda com tabela de atalhos), F7 (full-validation), F8 (daily), Escape (cancelar worker), Ctrl+O (abrir stream no mpv). Na janela de settings: Ctrl+S (salvar configurações), Escape (fechar — exceto quando editor de texto está focado). Dialog F1 lista todos os atalhos em tabela com zebra striping e fecha com Enter/Escape.

### Audit

#### ~~[P2-AUDIT-001] Code review completo da pipeline crítica~~ ✅ REVISADO

- **Resultado:** Sem regressões críticas encontradas. `slugify()` usa `[a-zA-Z0-9-]` — path traversal impossível via nome de fonte. `merge_playlists()` usa set de URLs para dedup — correto. `validate_playlist()` delega para ThreadPoolExecutor com max(1, workers) — robusto. `fetch_one_source()` fecha file handle corretamente. Limite de memória: design implica carregar playlist em memória; aceitável para até ~500k entradas (~200 MB). Timing attacks: fora do modelo de ameaça (ferramenta local).

#### ~~[P2-AUDIT-002] Security review (OWASP TOP 10)~~ ✅ REVISADO

- **Resultado:** Sem `shell=True` (sem injeção de shell). Path traversal em `resolve_static` protegido com `.resolve()` + check de parent. XSS: dashboard usa `html.escape()` + base64, `app.js` usa `escapeHtml()` consistentemente. Dois problemas encontrados e corrigidos:
  - `normalize_playlist` agora rejeita URLs com esquema não-media (ex: `javascript:`)
  - `openBtn.href` em `app.js` agora verifica `https?://` antes de atribuir URL
- **Restante:** CSRF não aplicável (servidor local sem autenticação nem side-effects externos).

---

## P3 — Nice-to-Have / Refinamentos

### Features

#### ~~[P3-FEAT-012] Dashboard com gráficos (Chart.js)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Histórico de validações em gráficos (sucesso%, streams por fonte, latência média).
- **Dificuldade:** Média
- **Fix:** `build_stats()` em `iptv_pipeline.py` agora inclui `history` (últimos 30 dias de `{date, success_rate, valid, total, merged}`). `index.html` recebeu `<section class="charts-grid">` com dois `<canvas>` (`successRateChart`, `validStreamsChart`) e CDN do Chart.js v4. `styles.css` tem grid + altura fixa. `app.js` tem `renderCharts()` que cria line chart (taxa de sucesso, violeta `#a78bfa`) e bar chart (streams válidos, esmeralda `#34d399`), com guard para CDN offline.

#### ~~[P3-FEAT-013] Notificações do sistema (desktop + Slack opcional)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Alertas de descobrimento completo, validação pronta, erro crítico como notificação do OS ou Slack webhook.
- **Dificuldade:** Média
- **Fix:** `notify_desktop(title, body, urgency, icon)` em `iptv_pipeline.py` usa `notify-send` quando disponível. Chamado ao fim de `run_full_validation` (sucesso → normal, falha → critical) e `run_update` (low). Suprimido com `IPTV_NO_NOTIFY=1`. Zero dependências Python.

#### ~~[P3-FEAT-014] Gerenciador visual de perfis na GUI~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Editor gráfico para criar/editar perfis ao invés de editar JSON manualmente.
- **Fix:** Tab "Perfis (editor)" adicionada ao settings window (`_build_profiles_editor_tab`). Lista scrollable de perfis à esquerda (Novo/Duplicar/▲▼/Remover); form à direita com: slug, title, description, sources (listbox+add/remove), include/exclude (CSV), prefer_validated (checkbox), max_entries (spinbox). Botões Salvar JSON e Recarregar. Salvar strip campos opcionais vazios. Zero mudança de comportamento no resto da GUI — 186 testes passam.

#### ~~[P3-FEAT-015] Suporte a VPN/Tor para fetch (contorno de bloqueios geográficos)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Algumas fontes bloqueiam por IP. Permitir rodar fetch através de VPN configurada.
- **Fix:** Seção "Proxy / VPN / Tor" adicionada ao settings tab (campos HTTP_PROXY, HTTPS_PROXY, NO_PROXY). `_proxy_env()` em `IptvGUI` lê a seção e retorna dict de env overrides. Injetado via `env=` em `_run_cmd` para update, validate, full-validation e daily. Suporta HTTP proxy e SOCKS5 (ex: `socks5h://127.0.0.1:9050` para Tor — curl tem suporte nativo). Campos em branco = sem override (usa vars de ambiente do sistema). 186 testes passam.

#### ~~[P3-FEAT-016] API REST completa~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Expandir control_room_server.py com endpoints para CLI remote (não só GUI).
- **Dificuldade:** Média
- **Fix:** `_start_pipeline_cmd(cmd, label)` adicionado — genérico, reutiliza `_update_state`/`_update_lock`, um job por vez. Endpoints adicionados: GET `/api/status` (estado atual do job), POST `/api/update`, `/api/fetch`, `/api/merge`, `/api/normalize`, `/api/profiles`, `/api/archive`, `/api/dashboard`. Todos disparam `./iptv <etapa>` em thread daemon. Resposta padrão `{"ok": bool, "message": str}`.

#### ~~[P3-FEAT-017] Batch operations (multi-select, delete, merge profiles)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Selecionar múltiplas entradas no dashboard e fazer ações em massa.
- **Dificuldade:** Média
- **Fix:** `app.js` — `checkedEntries = new Set()` para URLs marcadas. Checkbox adicionado em cada `<article class="entry">`. `updateBatchToolbar()` mostra/oculta a toolbar com contagem. Botões: "Todos visíveis" (seleciona `lastEntries.slice(0, renderLimit)`), "Limpar", "Exportar M3U" (gera blob M3U com `#EXTM3U` + `#EXTINF` formatado e dispara download). `index.html` — `<div id="batchToolbar">` com os botões. `styles.css` — `.batch-toolbar`, `.btn-ghost-sm`, `.btn-accent-sm`, `.entry.batch-checked`, grid `.entry` ajustado para 3 colunas (checkbox + logo + body).

### Improvements

#### ~~[P3-IMP-009] Migração para Python 3.12+ (remover deprecated)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Atualizar para latest Python, remover construtos deprecados.
- **Dificuldade:** Média
- **Fix:** Auditoria completa em Python 3.14.5. Zero `DeprecationWarning` / `PendingDeprecationWarning` em imports. Sem uso de `typing.List/Dict/Set/Tuple` (substituídos por builtins `list[]/dict[]`). Sem `distutils`, `cgi`, `asyncio.coroutine`, `imp`, `utcnow()`. `from __future__ import annotations` em todos os arquivos. `RawConfigParser` (parse_pls) — válido. `IO[str]` de `typing` ainda necessário (sem alias builtin). Nenhuma mudança de código necessária.

#### ~~[P3-IMP-010] Empacotamento como wheel/exe~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Distribuir como `pip install iptv-workspace` ou `.exe` no Windows.
- **Dificuldade:** Difícil
- **Fix:** `pyproject.toml` criado com `setuptools.build_meta`, layout `src/`, entry points `iptv-workspace = "iptv_ops:main"` e `iptv-gui = "iptv_gui:main"`, extras `rich` e `dev`. Instalável via `pip install -e .` no venv. Verificado: `iptv-workspace --help` funciona após `pip install -e .`.

#### ~~[P3-IMP-011] Suporte a modo light theme~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Opção em gui_settings.json para light mode além de dark.
- **Dificuldade:** Média
- **Fix:** `_DARK_COLORS` e `_LIGHT_COLORS` adicionados em `iptv_gui.py`. `_apply_palette(palette)` atualiza global `COLORS` in-place. `main()` lê `theme` de `gui_settings.json` antes de criar a janela Tk e chama `_apply_palette`. Settings window tem toggle Escuro/Claro (Radiobutton) salvo em `gui_settings.json["theme"]`. Aviso no log ao alterar: "reinicie a GUI para aplicar".

#### ~~[P3-IMP-012] Compressão de dados históricos~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Arquivos em `data/reports/` e `playlists/archive/` crescem rápido. Implementar compressão automática (gzip) com rotação.
- **Dificuldade:** Fácil
- **Fix:** `compress_old_data(min_age_days, dry_run)` em `iptv_pipeline.py` comprime dirs antigos de `data/reports/` e `playlists/archive/` em `tar.gz` e remove o dir original. Subcomando `./iptv compress-old --min-age-days 7 --dry-run` exposto em `iptv_ops.py`.

#### ~~[P3-IMP-013] CLI em subcomandos com rich formatting~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Migrar de argparse simples para Click ou Typer com help mais bonito.
- **Dificuldade:** Média
- **Fix:** `rich-argparse` instalado e adicionado a `requirements-dev.txt`. `iptv_ops.py` importa `RichHelpFormatter` com fallback gracioso para `argparse.HelpFormatter`. `build_parser()` usa `formatter_class=_HelpFormatter` — quando `rich-argparse` disponível, help tem syntax highlight e cores ANSI. `print_json()` usa `rich.print_json` quando `rich` disponível, com fallback para `json.dumps` padrão.

#### ~~[P3-IMP-014] Integração com systemd journal~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Logar para journal ao invés de arquivo para melhor observabilidade.
- **Dificuldade:** Fácil
- **Fix:** `feedback()` em `iptv_pipeline.py` detecta `JOURNAL_STREAM` no ambiente (set automaticamente pelo systemd) e adiciona prefixo de prioridade SD_JOURNAL (`<3>`/`<4>`/`<6>`/`<7>`) a cada linha. Sem overhead quando não está sob systemd. Zero dependências externas.

#### ~~[P3-IMP-015] Acessibilidade avançada e cancelamento no Electron~~ ✅ IMPLEMENTADO (2026-05-28)

- **Descrição:** Refinar o app Electron para navegação por teclado mais previsível, menos movimento automático e controle explícito de validações longas.
- **Dificuldade:** Média
- **Fix:** Search overlay e player agora têm focus trap, restauração de foco e atalhos seguros para IME; cards evitam acionamento duplicado por eventos de filhos; sidebar marca item ativo com `aria-current`; carrossel/scroll respeitam `prefers-reduced-motion`. Control Room adicionou POST `/api/cancel` protegido por token, que envia SIGINT ao job atual; o Electron expõe botão "cancelar" durante validação e mantém polling até o backend confirmar o fim do processo.

### Tests

#### ~~[P3-TEST-004] Testes de cobertura (Coverage.py)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Executar `coverage run` e gerar relatório de cobertura. Alvo: >80%.
- **Dificuldade:** Média
- **Fix:** Baseline atualizado: 186 testes, 57% cobertura total no escopo exercitado (pipeline 53%, ops 21%, control_room 27%; GUI Tk ainda sem cobertura direta). Relatório via `python -m coverage run -m pytest tests && python -m coverage report`. Ferramentas em `requirements-dev.txt`.

#### ~~[P3-TEST-005] Testes de performance (benchmark)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Fixtures com 10k+ streams, medir tempo de cada stage.
- **Dificuldade:** Média
- **Fix:** `tests/test_benchmarks.py` com 5 testes: `parse_playlist_file` 10k (<2s), 50k (<8s), escala linear (<8×); `merge_playlists` 5×10k (<10s); `normalize_playlist` 10k (<3s). Fixtures `scope="module"` em `tmp_path_factory`. URLs usam `.bench.test` para evitar `BLOCK_PATTERNS` de `example.com`. Suite completa: 186 testes passam.

#### ~~[P3-TEST-006] Testes de robustez (fuzzing)~~ ✅ IMPLEMENTADO (2026-05-27)

- **Descrição:** Gerar M3U malformadas aleatoriamente, testar parser não quebra.
- **Dificuldade:** Difícil
- **Fix:** `tests/test_fuzzing.py` com 39 testes em 3 classes: `TestMalformedM3U` (15 casos: arquivo vazio, header ausente, EXTINF sem URL, garbage binário, null bytes, CRLF/misto, latin-1, linhas longas, emoji, esquemas inválidos), `TestParseExtinfFuzzing` (13 casos parametrizados + 200 strings aleatórias), `TestRandomM3UFuzzing` (10 seeds com M3U aleatório misturando válidos e inválidos). Parser nunca crasha — retorna lista. Suite: 186 testes passam.

#### ~~[P3-TEST-007] Baseline formal de lint e tipos para Python~~ ✅ IMPLEMENTADO (2026-05-27)

- **Origem:** Auditoria 2026-05-27
- **Descrição:** `python3 -m mypy src tests` e `python3 -m ruff check .` não rodam porque `mypy` e `ruff` não estão instalados no ambiente.
- **Dificuldade:** Fácil
- **Fix:** `requirements-dev.txt` criado com mypy, ruff, coverage, pytest, pytest-mock. `ruff.toml` criado com `per-file-ignores` para E402 intencional em `control_room_server.py`. Todos os 20 erros mypy em `iptv_ops.py` e 9 em `iptv_pipeline.py` corrigidos — `python -m mypy src/iptv_pipeline.py src/iptv_ops.py` e `python -m ruff check .` passam sem erros. 186 testes passam.

#### ~~[P3-TEST-008] Configurar base branch para CodeRabbit/local review~~ ✅ IMPLEMENTADO (2026-05-27)

- **Origem:** Auditoria 2026-05-27
- **Descrição:** `coderabbit review --agent -t all` falhou porque o repositório não tem remoto/base branch inferível.
- **Dificuldade:** Fácil
- **Fix:** `git config coderabbit.baseBranch main` aplicado ao `.git/config` local. Comandos documentados em `docs/COMMANDS.md` (seção "Code Review"). Repositório local sem remoto — CodeRabbit usa branch `main` como base de comparação.

---

## P4 — Exploração / Backlog Distante

#### [P4-FEAT-018] Machine Learning para detecção de streams quebrados

- **Descrição:** Treinar modelo para prever qual stream vai quebrar baseado em padrões.
- **Dificuldade:** Muito Difícil

#### [P4-FEAT-019] Clustering de streams por QoS (latência, jitter)

- **Descrição:** Agrupar streams por qualidade observada, recomendar melhor baseado em histórico.
- **Dificuldade:** Difícil

#### [P4-FEAT-020] Suporte a livestreams (não só VOD)

- **Descrição:** Detectar e rastrear streams ao vivo (ex: transmissões futebol), gerar guia programação.
- **Dificuldade:** Muito Difícil

#### [P4-FEAT-021] Sincronização de playlists em múltiplas máquinas (cloud sync)

- **Descrição:** Sincronizar config e validated lists entre PC/laptop/NAS.
- **Dificuldade:** Muito Difícil

#### [P4-FEAT-022] Modo móvel da GUI (web responsive)

- **Descrição:** Acessar control room de smartphone.
- **Dificuldade:** Difícil

#### [P4-IMP-015] Rewrite em linguagem compiled (Rust/Go)

- **Descrição:** Python é lento para grandes validações. Rewrite crítico em Rust.
- **Dificuldade:** Muito Difícil
- **Custo-benefício:** Baixo, Python é OK para casos de uso atuais

#### [P4-AUDIT-003] Auditoria externa (security firm)

- **Descrição:** Contratar profissionais para review completo.
- **Dificuldade:** Despesa
- **Alvo:** Pré-release em produção

---

## Workflow Recomendado

### Sprint Curto (1-2 semanas)

1. **P3-FEAT-012** (Gráficos no dashboard) — evolução natural dos relatórios históricos

### Sprint Médio (1 mês)

1. **P3-FEAT-014** (Gerenciador visual de perfis) — reduz edição manual de JSON
2. **P3-TEST-004** (Coverage.py) — medir cobertura real antes de ampliar release
3. **P3-TEST-005** (benchmarks) — medir tempo/memória com fixtures grandes

### Sprint Longo (2-3 meses)

1. **P3-TEST-004** + **P3-TEST-005** + **P3-TEST-007** — base para release mais previsível
2. **P3-IMP-012** — compressão de dados históricos
3. **P3-IMP-014** — integração com systemd journal

---

## Métricas

| Métrica                    | Alvo                  | Status                                                                                                                                                                                                          |
| -------------------------- | --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Cobertura de testes        | 80%+                  | ⚠️ 186 testes / 57% coverage no escopo exercitado (parse, validate, integração, reports, profiles, Control Room, regressões Electron, HTTP text, visual theme, repo hygiene, Kodi network, fuzzing, benchmarks) |
| Type hints                 | 100%                  | ✅ 100% em `iptv_pipeline.py` e `iptv_ops.py`                                                                                                                                                                   |
| Bugs P0 abertos            | 0                     | ✅ 0 bugs conhecidos; 0 auditorias críticas abertas                                                                                                                                                             |
| Bugs P1 abertos            | 0-2                   | ✅ 0 bugs conhecidos; 0 auditorias altas abertas                                                                                                                                                                |
| Performance (discover)     | <2 min                | ✅ paralelo (8 workers + cache)                                                                                                                                                                                 |
| Performance (validate 10k) | <10 min               | ⚠️ ~15 min (preset `moderate` com cache)                                                                                                                                                                        |
| Uptime dashboard           | 99%+                  | ✅ rebuild automático em cada update                                                                                                                                                                            |
| Documentação               | 100% funções públicas | ⚠️ 68% (45/66 em iptv_pipeline.py)                                                                                                                                                                              |
| Perfis configurados        | —                     | ✅ 28 perfis (BR, LATAM, EU, US, temáticos)                                                                                                                                                                     |
| Dead code                  | 0                     | ✅ `_proxy_env_args()` removido                                                                                                                                                                                 |
| Electron prod audit        | 0 high/moderate       | ✅ `npm audit --omit=dev` limpo em 2026-05-27                                                                                                                                                                   |
| Electron dev/build audit   | 0 high/moderate       | ✅ `npm audit` limpo em 2026-05-27                                                                                                                                                                              |

---

## Dependências de Tarefas

```
P0-BUG-001 (Race condition)
  ↓
P0-BUG-003 (File descriptors)
  ↓
P1-TEST-002 (Mock HTTP)
  ↓
P1-TEST-001 (Parse EXTINF)
  ↓
P2-IMP-001 (Type hints)
  ↓
P2-AUDIT-001 (Code review)
```

Esta cadeia histórica já foi concluída até `P2-AUDIT-001`; mantenha-a apenas como registro do caminho crítico que estabilizou a pipeline.

Ou alternativamente, trabalhar em paralelo:

- **Thread A:** P0 bugs
- **Thread B:** P1 features (Caching, Rate limiting)
- **Thread C:** P1-2 tests (infra)
- **Thread D:** P2 audit/docs

---

## Notas Gerais

- **Prioridade vs Dificuldade:** Alguns P1 são fáceis (P1-BUG-008), outros difíceis (P1-BUG-005). Considerar ordenar por ROI.
- **Testes:** P0-P1 bugs devem ter testes antes de close.
- **Documentação:** Cada feature P1+ deve ter docs.
- **Reviews:** Código crítico (validate, fetch) requer review por dois olhares antes de merge.
- **Performance:** Baseline antes de otimizar. Usar `cProfile` + benchmark fixtures.
