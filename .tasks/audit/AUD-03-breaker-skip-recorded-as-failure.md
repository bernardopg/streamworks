---
id: AUD-03
title: "Pulo do circuit breaker gravado como falha testada"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, pipeline, fase-0]
related_tasks: [AUD-02, AUD-08, AUD-23]
last_updated: 2026-12-10
---
## Descrição

**Nível: Crítico.** Uma URL que ninguém testou vira falha no catálogo e envenena cofre, blocklist e gate da full ao mesmo tempo.

Na 2ª passagem, o detalhe de uma URL pulada pelo breaker recebe o prefixo `[transient]` antes de `[circuit-breaker]`. Com isso `_is_untested_skip` não reconhece o pulo, e o catálogo grava `failed`. O cofre conta essa falha, o auto-block do host usa a contagem e o gate da full lê `transient_unresolved`, que não inclui esses casos.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_pipeline.py:9520-9525` prefixa `[transient]`; `:8084` (`_is_untested_skip`) dá falso; `src/iptv_catalog.py:2276` grava `failed` [M].
- Run `2057cb55`: 2.503 falhas `failed` de um único host com esse detalhe; o motivo real era só `preflight_http=000` [M].
- O auto-block gravou o host com "2526 streams 0% ok", quando houve 62 testes reais: evidência inflada ~40× [M].
- Gate da full mede 2.966 transitórios não resolvidos (1,2%), enquanto `failure_classes.transient` é 21.774 (13,4%) [M].

### Impacto

Falhas falsas em milhares de URLs por run, bloqueio de host com evidência falsa e um gate cego ao próprio problema.

### Abordagem correta

Pulo é ausência de teste, nunca falha. O marcador do pulo tem de ser estrutural (campo), não texto prefixado, e o gate lê as classes de falha.

## Passos de implementação

- [ ] Marcar o resultado com `untested_reason="circuit_breaker"` em campo próprio, sem depender do texto do detalhe.
- [ ] `_is_untested_skip` lê o campo; o catálogo grava `skipped` para esses casos.
- [ ] O auto-block conta só testes reais.
- [ ] O gate da full passa a usar `failure_classes` e reprova acima do limiar de transitórios.
- [ ] Script de reparo opcional que reclassifica as falhas falsas já gravadas no `catalog.db` (dry-run primeiro).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste de regressão: URL pulada pelo breaker na 2ª passagem é gravada `skipped`, não `failed`.
- [ ] Teste: `suggest_collapsed_hosts` ignora pulos ao calcular a taxa de sucesso.
- [ ] Teste do gate: 13% de transitórios em `failure_classes` reprova a full sintética.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Falhas `failed` com detalhe de breaker | 2.503 num host (full `2057cb55`) | 0 | consulta ao `catalog.db` do run |
| Hosts auto-bloqueados com evidência de pulo | ≥ 1 | 0 | `blocked_hosts.txt` + relatório do host-block |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
