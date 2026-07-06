# PLAN.md — Streamworks

Roadmap de longo prazo, backlog exploratório e dependências de tarefas.

---

## P1 — Plano Ativo / Frontend Electron iPad

#### [P1-ELECTRON-RESP-001] Responsividade impecável para iPad 6ª geração

- **Status:** Aberto.
- **Documento fonte:** `docs/ELECTRON_IPAD_RESPONSIVE_PLAN.md`.
- **Alvo:** iPad 6ª geração em iPadOS 17.7.11 (`768x1024` retrato, `1024x768` paisagem), mantendo o Electron desktop intacto.
- **Escopo:** breakpoints/tokens CSS, shell principal, sidebar drawer/rail/full, hero, status overview, cards, rows, grid, busca, player e painéis internos.
- **Critério de conclusão:** sem overflow horizontal; nenhum texto sobreposto; botões essenciais com 44px+; nada essencial depende de hover; sidebar não rouba espaço no iPad; hero mostra conteúdo abaixo na primeira dobra; busca/player funcionam bem por toque.
- **Validação mínima:** `cd app && npm run typecheck && npm run test:unit`; screenshots ou smoke visual em `390x844`, `430x932`, `768x1024`, `820x1180`, `1024x768`, `1366x768`, `1440x900`.

---

## P4 — Exploração / Backlog Distante

#### ~~[P4-FEAT-018] Machine Learning para detecção de streams quebrados~~ ✅ IMPLEMENTADO (2026-05-29)

- **Descrição:** Prediz quais streams válidos têm maior probabilidade de quebrar no futuro usando sinais históricos e operacionais auditáveis.
- **Implementação:** `src/iptv_predictive.py`, modelo determinístico stdlib-only com disponibilidade histórica, latência, confiabilidade do host e taxa de sucesso da fonte. Integrado em `validate_playlist()`, `build_stats()`, payload do dashboard e relatório HTML.
- **Saídas:** `data/reports/<data>/predictions.json`, `playlists/current/at_risk.m3u`, campos `predictions`/`at_risk_playlist` em `validation.json`, métricas `predicted_high_risk` e `predicted_at_risk` em `latest.json`.
- **Teste:** `tests/test_predictive_failures.py` e `tests/test_reports.py::TestRenderValidationReportHtml::test_prediction_summary_shown_when_present`.

#### ~~[P4-FEAT-019] Clustering de streams por QoS (latência, disponibilidade, host)~~ ✅ IMPLEMENTADO (2026-05-28)

- **Descrição:** Agrupa streams válidos por score QoS determinístico, recomenda melhor stream por canal/`tvg-id` e gera playlist deduplicada.
- **Implementação:** `src/iptv_qos.py`, latência em `ValidationCache`, integração em `validate_playlist()`.
- **Saídas:** `data/reports/<data>/qos.json`, `playlists/current/qos_best.m3u`, campos `qos`/`qos_playlist` em `validation.json`, métricas QoS em `latest.json`.
- **Teste:** `tests/test_qos.py`.

#### ~~[P4-FEAT-020] Suporte a livestreams (não só VOD)~~ ✅ IMPLEMENTADO (2026-05-29)

- **Descrição:** Detecta streams ao vivo válidos, separa VOD, consolida canais duplicados e gera guia dinâmico rolling.
- **Implementação:** `src/iptv_live.py`, integração best-effort em `validate_playlist()`, métricas em `build_stats()` e payload do dashboard.
- **Saídas:** `data/reports/<data>/live_guide.json`, `playlists/current/live.m3u`, campos `live_guide`/`live_playlist` em `validation.json`, métricas `live_streams`, `live_channels`, `live_programs_now` em `latest.json`.
- **Teste:** `tests/test_live_guide.py`.

#### ~~[P4-FEAT-021] Sincronização de playlists em múltiplas máquinas (cloud sync)~~ ✅ IMPLEMENTADO (2026-05-28)

- **Descrição:** Sincronizar config e playlists atuais entre PC/laptop/NAS com bundle ZIP portátil e envio opcional via rclone/S3.
- **Implementação:** `cloud-sync-export`, `cloud-sync-import` e `cloud-sync-push` em `src/iptv_ops.py`, com manifesto SHA-256 e proteção contra Zip Slip.
- **Teste:** `tests/test_cloud_sync.py`.

#### ~~[P4-FEAT-022] Modo móvel da GUI (web responsive)~~ ✅ IMPLEMENTADO (2026-05-28)

- **Descrição:** Acessar Streamworks pelo smartphone com navegação rápida touch-first e layout compacto.
- **Implementação:** `src/webui/index.html` e `src/webui/styles.css` com viewport safe-area, dock móvel sticky, anchors rápidos para busca/player/lista e breakpoints de 720/480px.
- **Teste:** `tests/test_visual_theme_contract.py`.

#### [P4-IMP-015] Rewrite em linguagem compiled (Rust/Go)

- **Descrição:** Python é lento para grandes validações. Rewrite do core de validação em Rust.
- **Dificuldade:** Muito Difícil
- **Custo-benefício:** Baixo — Python é OK para casos de uso atuais. Revisitar se validação de 100k+ streams tornar-se recorrente.

#### [P4-AUDIT-003] Auditoria externa (security firm)

- **Descrição:** Contratar profissionais para review completo de segurança.
- **Dificuldade:** Despesa
- **Alvo:** Pré-release em produção / distribuição pública.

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

Esta cadeia histórica foi concluída até `P2-AUDIT-001`. Mantida como registro do caminho crítico que estabilizou a pipeline.

### Dependências abertas

```
P2-TEST-011 (cobertura 80% real)
  status: aberto — 251 testes; coverage precisa ser instalado/medido no ambiente atual
  bloqueia: meta formal de 80% coverage

P4-IMP-015 (rewrite Rust/Go)
  depende de: validação recorrente de 100k+ streams ou gargalo Python comprovado
  bloqueia: ganho estrutural de performance em escala maior

P4-AUDIT-003 (auditoria externa)
  depende de: intenção de distribuição pública/produção
  bloqueia: validação independente de segurança
```

---

## Notas de Arquitetura

- **Config → Pipeline → Output** — arquivos de config são a única fonte de verdade; saídas são determinísticas e reprodutíveis.
- **Monkeypatch-friendly** — globais de path (`CONFIG_DIR`, `REPORTS_DIR`, etc.) e `VALIDATION_CACHE_PATH` sempre resolvidos em tempo de chamada, não em tempo de definição.
- **CLI-first, GUI-optional** — toda lógica em `iptv_pipeline.py`; GUI é wrapper sobre subprocessos `./iptv`; Streamworks importa do pipeline.
- **Testes:** P0-P1 bugs devem ter testes antes de close.
- **Performance:** Baseline antes de otimizar. Usar `cProfile` + benchmark fixtures.
- **Reviews:** Código crítico (validate, fetch) requer review por dois olhares antes de merge.
