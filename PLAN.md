# PLAN.md — IPTV Workspace

Roadmap de longo prazo, backlog exploratório e dependências de tarefas.

---

## P4 — Exploração / Backlog Distante

#### [P4-FEAT-018] Machine Learning para detecção de streams quebrados

- **Descrição:** Treinar modelo para prever qual stream vai quebrar baseado em padrões históricos (latência, taxa de falha, horário, fonte).
- **Dificuldade:** Muito Difícil
- **Custo-benefício:** Baixo no curto prazo; útil quando histórico de validações for > 6 meses.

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

- **Descrição:** Acessar Control Room pelo smartphone com navegação rápida touch-first e layout compacto.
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
P2-TEST-009 (cobertura funções críticas)
  status: em progresso contínuo — 246 testes; meta 80% ainda pendente
  bloqueia: meta de 80% coverage

P4-FEAT-018 (ML preditivo)
  depende de: histórico real amplo de validações (> 6 meses)
  bloqueia: predição probabilística de quebra futura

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
- **CLI-first, GUI-optional** — toda lógica em `iptv_pipeline.py`; GUI é wrapper sobre subprocessos `./iptv`; Control Room importa do pipeline.
- **Testes:** P0-P1 bugs devem ter testes antes de close.
- **Performance:** Baseline antes de otimizar. Usar `cProfile` + benchmark fixtures.
- **Reviews:** Código crítico (validate, fetch) requer review por dois olhares antes de merge.
