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

#### [P2-FEAT-009] Suporte a Kodi via UPNP/DLNA (além de local filesystem)
- **Descrição:** Playlist pode ficar em NAS/servidor remoto ao invés de só local.
- **Dificuldade:** Difícil
- **Requisitos:** UPNP/DLNA client, SMB/NFS mounting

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

#### [P2-IMP-004] Refatoração do GUI em componentes menores
- **Descrição:** `iptv_gui.py` tem 1800+ linhas, uma mega-classe. Dividir em classes menores: `LogPane`, `ActionButtons`, `SettingsPanel`, etc.
- **Dificuldade:** Difícil
- **Benefício:** Testabilidade, manutenibilidade

#### ~~[P2-IMP-005] Documentação de funções com docstrings~~ ✅ IMPLEMENTADO (2026-05-04)
- **Fix:** Docstrings adicionadas nas funções públicas de `iptv_pipeline.py`: pipeline (discover, fetch, merge, normalize, validate, build_profiles, build_stats, archive, daily), parsers (parse_extinf, render_extinf, parse_playlist_file, write_playlist), utilitários (feedback, slugify, read_lines, read_json_file, http_text, download_file, ensure_parent), métodos de classe (ValidationCache.get/set/purge_expired/stats, HostRateLimiter.borrow), e auxiliares (entries_to_cards, profile_matches, entry_host, iter_playlist_files, resolve_profile_input). Cobertura: 45/66 (68%) — restantes são funções CLI internas (build_parser, main), loaders com nome autoexplicativo (load_filters, today_str…) e lambdas auxiliares (esc, pct).

#### [P2-IMP-006] Performance profiling de `discover_sources()`
- **Descrição:** Identificar bottlenecks (crawl, regex parsing, I/O) e otimizar.
- **Dificuldade:** Média
- **Ferramentas:** `cProfile`, `line_profiler`
- **Alvo:** <2 min para descobrimento com 10 seeds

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

#### [P3-FEAT-012] Dashboard com gráficos (Chart.js)
- **Descrição:** Histórico de validações em gráficos (sucesso%, streams por fonte, latência média).
- **Dificuldade:** Média
- **Setup:** Chart.js ou D3.js + dados históricos

#### [P3-FEAT-013] Notificações do sistema (desktop + Slack opcional)
- **Descrição:** Alertas de descobrimento completo, validação pronta, erro crítico como notificação do OS ou Slack webhook.
- **Dificuldade:** Média

#### [P3-FEAT-014] Gerenciador visual de perfis na GUI
- **Descrição:** Editor gráfico para criar/editar perfis ao invés de editar JSON manualmente.
- **Dificuldade:** Difícil

#### [P3-FEAT-015] Suporte a VPN/Tor para fetch (contorno de bloqueios geográficos)
- **Descrição:** Algumas fontes bloqueiam por IP. Permitir rodar fetch através de VPN configurada.
- **Dificuldade:** Difícil

#### [P3-FEAT-016] API REST completa
- **Descrição:** Expandir control_room_server.py com endpoints para CLI remote (não só GUI).
- **Dificuldade:** Média

#### [P3-FEAT-017] Batch operations (multi-select, delete, merge profiles)
- **Descrição:** Selecionar múltiplas entradas no dashboard e fazer ações em massa.
- **Dificuldade:** Média

### Improvements

#### [P3-IMP-009] Migração para Python 3.12+ (remover deprecated)
- **Descrição:** Atualizar para latest Python, remover construtos deprecados.
- **Dificuldade:** Média

#### [P3-IMP-010] Empacotamento como wheel/exe
- **Descrição:** Distribuir como `pip install iptv-workspace` ou `.exe` no Windows.
- **Dificuldade:** Difícil

#### [P3-IMP-011] Suporte a modo light theme
- **Descrição:** Opção em gui_settings.json para light mode além de dark.
- **Dificuldade:** Média

#### [P3-IMP-012] Compressão de dados históricos
- **Descrição:** Arquivos em `data/reports/` e `playlists/archive/` crescem rápido. Implementar compressão automática (gzip) com rotação.
- **Dificuldade:** Fácil

#### [P3-IMP-013] CLI em subcomandos com rich formatting
- **Descrição:** Migrar de argparse simples para Click ou Typer com help mais bonito.
- **Dificuldade:** Média

#### [P3-IMP-014] Integração com systemd journal
- **Descrição:** Logar para journal ao invés de arquivo para melhor observabilidade.
- **Dificuldade:** Fácil

### Tests

#### [P3-TEST-004] Testes de cobertura (Coverage.py)
- **Descrição:** Executar `coverage run` e gerar relatório de cobertura. Alvo: >80%.
- **Dificuldade:** Média

#### [P3-TEST-005] Testes de performance (benchmark)
- **Descrição:** Fixtures com 10k+ streams, medir tempo de cada stage.
- **Dificuldade:** Média

#### [P3-TEST-006] Testes de robustez (fuzzing)
- **Descrição:** Gerar M3U malformadas aleatoriamente, testar parser não quebra.
- **Dificuldade:** Difícil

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

1. **P2-FEAT-009** (Kodi via UPNP/DLNA) — destrava uso fora do filesystem local
2. **P2-FEAT-010** (Player integrado no dashboard) — fecha a experiência web sem player externo
3. **P2-IMP-004** (Refatoração da GUI) — reduz risco antes de novas features visuais

### Sprint Médio (1 mês)

1. **P2-IMP-005** (Docstrings públicas) — melhora manutenção e descoberta por IDE
2. **P2-IMP-006** (Profiling de discover) — confirma gargalos após paralelização/cache
3. **P2-IMP-008** (UX da GUI) — atalhos e importação mais fluida

### Sprint Longo (2-3 meses)

1. **P3-FEAT-012** (Gráficos no dashboard) — evolução natural dos relatórios históricos
2. **P3-FEAT-014** (Gerenciador visual de perfis) — reduz edição manual de JSON
3. **P3-TEST-004** + **P3-TEST-005** (Coverage e benchmark) — base para release mais previsível

---

## Métricas

| Métrica | Alvo | Status |
|---------|------|--------|
| Cobertura de testes | 80%+ | ⚠️ 111 testes (parse, validate, integração, reports, profiles) |
| Type hints | 100% | ✅ 100% em `iptv_pipeline.py` e `iptv_ops.py` |
| Bugs P0 abertos | 0 | ✅ 0 (ET import bug corrigido 2026-05-02) |
| Bugs P1 abertos | 0-2 | ✅ 0 |
| Performance (discover) | <2 min | ✅ paralelo (8 workers + cache) |
| Performance (validate 10k) | <10 min | ⚠️ ~15 min (preset `moderate` com cache) |
| Uptime dashboard | 99%+ | ✅ rebuild automático em cada update |
| Documentação | 100% funções públicas | ⚠️ 68% (45/66 em iptv_pipeline.py) |
| Perfis configurados | — | ✅ 28 perfis (BR, LATAM, EU, US, temáticos) |
| Dead code | 0 | ✅ `_proxy_env_args()` removido |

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
