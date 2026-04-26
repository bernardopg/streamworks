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

#### [P0-BUG-001] Race condition em validação paralela com lock file
- **Descrição:** `validate_playlist()` usa lock file mas não sincroniza adequadamente entre múltiplas instâncias de GUI/CLI rodando simultaneamente. Pode gerar arquivos corrompidos em `data/validated/`.
- **Dificuldade:** Difícil
- **Reprodução:** `./iptv validate &` e depois `./iptv validate` em outro terminal
- **Impacto:** Perda de dados, validações inconsistentes
- **Notas:** Considerar usar `fcntl.flock()` ou redis/sqlite transacional ao invés de simples lock file

#### [P0-BUG-002] Download de M3U com charset não-UTF8 causa corrupção silenciosa
- **Descrição:** `download_file()` e `http_text()` usam `errors="ignore"` que silencia caracteres inválidos ao invés de falhar com log. Resultado: playlists com nomes truncados/corrompidos.
- **Dificuldade:** Média
- **Impacto:** Entradas M3U inválidas passam pela normalização
- **Solução:** Tentar detecção de charset (chardet), logar warnings, opcionalmente rejeitar downloads com encoding quebrado

#### [P0-BUG-003] Timeout em `fetch_one_source()` não libera conexões
- **Descrição:** `urlopen()` com timeout pode deixar sockets abertos se não fechar explicitamente. Com 32 workers e timeout curto, rapidamente esgota file descriptors.
- **Dificuldade:** Média
- **Impacto:** `Too many open files` em validações longas
- **Solução:** Usar `try...finally` ou context manager em todas as chamadas de `urlopen()`

#### [P0-BUG-004] GUI congela ao rodar validações longas (sem worker thread)
- **Descrição:** `validate_playlist()` chamado diretamente do thread principal da GUI bloqueia event loop Tk.
- **Dificuldade:** Média
- **Impacto:** Interface fica travada, usuário acha que app quebrou
- **Solução:** Garantir que todos os comandos pesados rodam em `self.worker_thread` (já parcialmente feito, mas há gaps)

### Features Críticas

#### [P0-FEAT-001] Suporte a autenticação de fontes (Basic Auth, Bearer tokens)
- **Descrição:** Alguns feeds M3U exigem autenticação. Pipeline ignora completamente Basic Auth ou Bearer tokens em URLs.
- **Dificuldade:** Média
- **Exemplos:** Fontes privadas com `http://user:pass@host/playlist.m3u`
- **Solução:** Parse credenciais de URL, passe em headers HTTP ou urllib2 auth handlers
- **Notas:** Considerar ofuscar senhas em logs

---

## P1 — Funcionalidades Essenciais / Bugs Graves

### Bugs

#### [P1-BUG-005] Descoberta (discover) muito lenta para lista grande de seeds
- **Descrição:** `discover_sources()` crawla GitHub com requests sequencial + parsing HTML regex. Com 10+ seeds, leva minutos. Sem indicação de progresso.
- **Dificuldade:** Difícil
- **Impacto:** UX ruim, usuários desistem de rodar `./iptv daily`
- **Solução:**
  1. Paralelizar crawl com ThreadPoolExecutor
  2. Adicionar logging de progresso com `--progress-every`
  3. Considerar cache de descobertas por 24h
  4. Implementar early exit se atingir `max_links`

#### [P1-BUG-006] EPG parsing aceita malformed XMLTV sem erro
- **Descrição:** `load_epg_urls()` lê lista de URLs mas não valida se os EPGs são XMLTV válidos até render do dashboard. Dashboard quebra silenciosamente se EPG mal-formado.
- **Dificuldade:** Média
- **Solução:** Validar EPG ao carregar (schema XSD ou regex simples), logar erros, skip EPG quebrado

#### [P1-BUG-007] Filtros em regex inválido causam crash em normalize
- **Descrição:** User edita `config/filters.txt` com regex quebrado → `load_filters()` faz fallback silencioso para `re.escape()`. Mas se regex é intenção, silenciosamente vira literal.
- **Dificuldade:** Fácil
- **Solução:** Adicionar validação ao carregar, logar warning se houver fallback, opcionalmente mostrar na GUI

#### [P1-BUG-008] Cron automation não sobrevive reboot (systemd falha silenciosamente)
- **Descrição:** `write_systemd_user_unit()` cria timer em `~/.config/systemd/user/` mas user daemons não iniciam automaticamente. Timer fica inativo até usuário fazer login.
- **Dificuldade:** Fácil (docs) → Média (implementação)
- **Solução:** Logar aviso se `systemd --user status` falhar. Oferecer fallback para cron. Documentar que systemd-logind deve estar ativo.

#### [P1-BUG-009] Dashboard `latest.json` fica desatualizado após erro no pipeline
- **Descrição:** Se `validate` falha no meio, `latest.json` não é regenerado. GUI mostra métricas antigas como se fossem recentes.
- **Dificuldade:** Fácil
- **Solução:** Sempre regenerar `latest.json` antes de finalizar, mesmo em erro. Ou adicionar timestamp de validade.

### Features Essenciais

#### [P1-FEAT-002] Caching de validações por stream
- **Descrição:** Validação re-testa streams já testados 10 vezes. Com 10k streams, é desperdício. Implementar cache TTL (24h por padrão).
- **Dificuldade:** Média
- **Solução:** Cache em SQLite com (url, timestamp, status, latency). `validate_playlist()` consulta cache primeiro, só testa se TTL expirou.
- **Benefício:** 50-70% mais rápido em runs subsequentes

#### [P1-FEAT-003] Rate limiting inteligente durante fetch/validate
- **Descrição:** Alguns servidores dropp conexões se recebem muitos requests em paralelo. Implementar backoff exponencial e per-host concurrency limits.
- **Dificuldade:** Difícil
- **Solução:** Rastrear per-host `requests_in_flight`, respeitarminWaitBetweenRequests por host, rejeitar se 429 (Too Many Requests)

#### [P1-FEAT-004] Suporte a playlist em formatos além de M3U (XSPF, PLS, JSON)
- **Descrição:** Algumas fontes servem XSPF ou PLS. Pipeline só parseia M3U.
- **Dificuldade:** Média
- **Solução:** Detectar MIME type ou extensão, implementar `parse_xspf()` e `parse_pls()`, converter para Entry.

#### [P1-FEAT-005] Geração de relatório HTML visual (não só JSON/CSV)
- **Descrição:** `data/reports/<date>/validation.json` é máquina-legível. Falta dashboard de relatórios em HTML renderizado dinamicamente mostrando streams por status, fonte, latência, etc.
- **Dificuldade:** Média
- **Solução:** Template HTML + Jinja2 ou f-strings, gera `data/reports/<date>/report.html`. GUI abre em browser.

#### [P1-FEAT-006] Alertas ao encontrar streams quebrados em massa
- **Descrição:** Se de repente 50% dos streams de uma fonte falha, usuário deve ser notificado. Atualmente tem que ler CSV manualmente.
- **Dificuldade:** Média
- **Solução:** Comparar taxa de sucesso com baseline (média móvel), trigger alerta se queda > 30%. Opcionalmente enviar para syslog ou arquivo.

### Tests

#### [P1-TEST-001] Testes unitários para `parse_extinf()`
- **Descrição:** Função crítica que parseia `#EXTINF:-1, tvg-id="xxx"...` aceita variações. Sem testes, refatoração é perigosa.
- **Dificuldade:** Fácil
- **Exemplos de casos:**
  - Atributos em ordem diferente
  - Aspas simples vs duplas
  - Caracteres Unicode no título
  - Linhas malformadas
- **Cobertura alvo:** 100%

#### [P1-TEST-002] Testes para `validate_playlist()` com mock HTTP
- **Descrição:** Validação paralela é difícil testar com HTTP real. Mock com respostas prefixadas acelera testes.
- **Dificuldade:** Média
- **Setup:** Mock `urlopen`, simular sucesso/falha/timeout, validar saída
- **Cobertura alvo:** 80%+ dos caminhos

#### [P1-TEST-003] Testes de integração: fetch → merge → normalize → validate
- **Descrição:** Testar fluxo completo com playlists pequenas (100-500 entradas).
- **Dificuldade:** Média
- **Setup:** Fixtures com M3U conhecidas, validar outputs esperados

---

## P2 — Melhorias Importantes

### Features

#### [P2-FEAT-007] Suporte a múltiplos perfis de teste (rápido, moderado, completo)
- **Descrição:** Atualmente `--workers` e `--timeout` são parâmetros soltos. Implementar presets nomeados na GUI e CLI.
- **Dificuldade:** Fácil
- **Exemplos:**
  - `test-fast`: 64 workers, 5s timeout
  - `test-moderate`: 32 workers, 15s timeout (padrão)
  - `test-thorough`: 16 workers, 30s timeout
- **Locais:** `config/test_presets.json` ou embutido em `gui_settings.json`

#### [P2-FEAT-008] Histórico de validações comparáveis
- **Descrição:** Manter snapshots de validação e permitir comparar "quantos streams quebraram desde segunda?"
- **Dificuldade:** Média
- **Solução:** Serializar resultados de validação por data em banco (ou JSON estruturado), adicionar "compare" na GUI

#### [P2-FEAT-009] Suporte a Kodi via UPNP/DLNA (além de local filesystem)
- **Descrição:** Playlist pode ficar em NAS/servidor remoto ao invés de só local.
- **Dificuldade:** Difícil
- **Requisitos:** UPNP/DLNA client, SMB/NFS mounting

#### [P2-FEAT-010] Player integrado no web dashboard (sem mpv externo)
- **Descrição:** Clicar em stream no dashboard abre player no browser (HLS/DASH).
- **Dificuldade:** Difícil
- **Requisitos:** video.js ou hls.js, CORS headers no servidor

#### [P2-FEAT-011] Export de playlists com subcódigos de região/idioma
- **Descrição:** Ex: `profiles/pt-br-sports.m3u` contendo só canais em português esportivos.
- **Dificuldade:** Média
- **Solução:** Estender `config/profiles.json` com tags de idioma/região, filtrar por elas

### Improvements

#### [P2-IMP-001] Type hints completos em todo o código
- **Descrição:** Código tem type hints parciais. Completar cobertura de 100%, rodar `mypy --strict`.
- **Dificuldade:** Média
- **Arquivos:** iptv_pipeline.py, iptv_ops.py, iptv_gui.py, control_room_server.py
- **Benefício:** IDE completions, detecção de bugs estáticos

#### [P2-IMP-002] Logging estruturado (JSON) ao invés de print()
- **Descrição:** Atualmente usa `print()` em vários lugares. Trocar por `logging` module com formatter JSON opcional.
- **Dificuldade:** Média
- **Benefício:** Fácil parsing em ferramentas, rastreamento distribuído possível

#### [P2-IMP-003] Remover duplicação de código em iptv_ops.py e iptv_pipeline.py
- **Descrição:** Funções como `read_json_file()`, `read_lines()` estão em ambos. Mover para módulo `iptv_common.py`.
- **Dificuldade:** Fácil
- **Impacto:** ~200 linhas de DRY violação

#### [P2-IMP-004] Refatoração do GUI em componentes menores
- **Descrição:** `iptv_gui.py` tem 1800+ linhas, uma mega-classe. Dividir em classes menores: `LogPane`, `ActionButtons`, `SettingsPanel`, etc.
- **Dificuldade:** Difícil
- **Benefício:** Testabilidade, manutenibilidade

#### [P2-IMP-005] Documentação de funções com docstrings
- **Descrição:** Funções principais carecem de docstrings. Adicionar para que type checkers e IDE geren completions automáticas.
- **Dificuldade:** Média
- **Cobertura alvo:** 100% de funções públicas

#### [P2-IMP-006] Performance profiling de `discover_sources()`
- **Descrição:** Identificar bottlenecks (crawl, regex parsing, I/O) e otimizar.
- **Dificuldade:** Média
- **Ferramentas:** `cProfile`, `line_profiler`
- **Alvo:** <2 min para descobrimento com 10 seeds

#### [P2-IMP-007] Suporte a proxy HTTP em variável de ambiente
- **Descrição:** Alguns usuários estão atrás de proxy corporativo.
- **Dificuldade:** Fácil
- **Solução:** Ler `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` (padrão urllib) e passer para `urlopen()` via `urllib.request.ProxyHandler`

#### [P2-IMP-008] Melhorias de UX na GUI (atalhos de teclado, drag-and-drop)
- **Descrição:** GUI não tem atalhos além de Ctrl+, F5, F6. Adicionar F1 para help, Ctrl+S para salvar settings, drag-and-drop para importar config.
- **Dificuldade:** Média
- **Benefício:** Experiência mais fluida

### Audit

#### [P2-AUDIT-001] Code review completo da pipeline crítica
- **Descrição:** Validar lógica de `validate_playlist()`, `fetch_sources()`, `merge_playlists()` para edge cases.
- **Dificuldade:** Difícil (requer expertise)
- **Checklist:**
  - [ ] Tratamento de caracteres inválidos
  - [ ] Limites de memória (streams.json gigante)
  - [ ] Timing attacks em HTTP (algum servidor mede?)
  - [ ] Corretude de merge (duplicatas, ordem)

#### [P2-AUDIT-002] Security review (OWASP TOP 10)
- **Descrição:** Verificar injeção (regex, shell, path traversal), XSS em dashboard, CSRF em web server.
- **Dificuldade:** Difícil (requer security expertise)
- **Checklist:**
  - [ ] Command injection em `subprocess.run()`
  - [ ] Path traversal em `open()` com user input
  - [ ] XSS em `render_extinf()` e dashboard HTML
  - [ ] CSRF tokens em web server (se aplicável)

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

1. **P0-BUG-001** (Race condition) — Bloqueador crítico
2. **P0-BUG-003** (File descriptors) — Impacto alto
3. **P1-BUG-005** (Discover lento) — UX crítica

### Sprint Médio (1 mês)

1. **P1-FEAT-002** (Caching) — Alto benefício, médio esforço
2. **P1-TEST-001** + **P1-TEST-002** (Testes unitários) — Infra crítica
3. **P2-IMP-001** (Type hints) — Qualidade de código

### Sprint Longo (2-3 meses)

1. **P2-FEAT-007** + **P2-FEAT-008** (Histórico) — Featureset completo
2. **P2-AUDIT-001** + **P2-AUDIT-002** (Code review) — Antes de Release 1.0
3. **P3-IMP-004** (Refatoração GUI) — Facilita features futuras

---

## Métricas

| Métrica | Alvo | Status |
|---------|------|--------|
| Cobertura de testes | 80%+ | ❌ 0% (nenhum teste automatizado) |
| Type hints | 100% | ⚠️ 40% |
| Bugs P0 abertos | 0 | ❌ 4 |
| Bugs P1 abertos | 0-2 | ❌ 5 |
| Performance (discover) | <2 min | ❌ 5-10 min |
| Performance (validate 10k) | <10 min | ⚠️ 15-20 min |
| Uptime dashoboard | 99%+ | ⚠️ 95% |
| Documentação | 100% funções públicas | ⚠️ 30% |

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

