---
id: AUD-02
title: "Cofre esconde um terço do pool linear, até na full"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, pipeline, fase-1]
related_tasks: [AUD-21, AUD-22]
last_updated: 2026-12-17
---
## Descrição

**Nível: Crítico.** Um terço das URLs lineares nunca é testado, e a full, que deveria ser a verdade de campo, herda o mesmo ponto cego.

O cofre (`StreamVault`) põe URLs reprovadas em descanso de 3 a 56 dias por classe de falha, e elas não são testadas nesse período. O gate da full trata esse pulo como intencional (`iptv_quality.py:9`), então a full também não testa um terço do pool. A liberação parcial (probation) retesta só uma fatia, e classes soft (transitório, 403, geo) entram no mesmo descanso longo das definitivas.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Daily `48dc5477`: 80.384 URLs não testadas por estarem no cofre (34,8% do normalizado) [M].
- Full `2057cb55`: 84.466 URLs no cofre (34,2%) [M].
- A probation do daily recuperou 303 de 4.367 retestadas (6,9%) [M].
- Comentário em `src/iptv_pipeline.py:656-661`: 30% de uma amostra de 200 URLs do cofre respondia [M].
- Classes soft descansam de 3 a 56 dias (`src/iptv_vault.py:57-89`) [M].

### Impacto

De ~5,5 mil (6,9%) a ~24 mil (30%) URLs vivas escondidas por run [I].

### Abordagem correta

A full é o único run sem cache e deve testar tudo, inclusive o cofre. Ela passa a recalibrar o cofre: quem respondeu sai, e a taxa de recuperação por classe ajusta o tempo de descanso. Classes soft não ganham descanso longo.

## Passos de implementação

- [x] Flag `ignore_vault` ligada na full; o gate da full deixa de aceitar o pulo do cofre como intencional (`IPTV_STREAM_VAULT_IGNORE=1` no `run_full_validation_remote.sh`; `_INTENTIONAL_NOT_TESTED` só com DRM).
- [x] Ao fim da full, liberar do cofre toda URL que respondeu e gravar a taxa de recuperação por classe (tabela `vault_recovery`).
- [x] Limitar o descanso das classes soft (transitório, 403, geo) a no máximo 3 dias (`IPTV_STREAM_VAULT_SOFT_MAX_DAYS`).
- [x] Descanso por classe passa a ser derivado da taxa medida na full anterior, com teto configurável (`VaultPolicy.class_max_days`, `IPTV_STREAM_VAULT_RECOVERY_FULL_PCT`).
- [x] Relatório do cofre por classe: entradas, saídas, recuperadas na full (`stream_vault.by_class` e `stream_vault.recovery`).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: com `ignore_vault`, uma URL em descanso é testada; sem a flag, é pulada (`tests/test_vault_full_recalibration.py`).
- [x] Teste: URL do cofre aprovada na full sai do cofre e o descanso da classe é recalculado.
- [x] Teste: classe soft nunca recebe descanso acima do teto.
- [x] Teste do gate da full: pulo do cofre deixa de contar como cobertura (`tests/test_stream_vault.py::test_quality_gates_reject_vault_skips_in_the_full`).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| URLs no cofre sem teste na full | 84.466 | 0 | `not_tested_reasons` da full |
| URLs recuperadas do cofre na full | não medido | medido por classe | relatório do cofre |
| Canais com variante ok no daily seguinte | 75.035 | > 75.035 | `funnel.json` (AUD-19) |
| Duração da full | 7h16 | ≤ 9h | run-state da full |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui: full `38ab6dac` e daily `57be9149` (Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-11: código e testes no branch `fix/aud-02-vault-full`. O benchmark sai da full de quarta, 2026-12-16; o status fica em `To Do` pelo WIP 2 enquanto AUD-03 e AUD-41 esperam medição.
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-16, full `38ab6dac` (12:00–14:55, `IPTV_STREAM_VAULT_IGNORE=1`), pool BR de 63.794 URLs: 0 URLs sem teste por cofre (linha de base 84.466 na full `2057cb55`, antes do escopo BR); os não testados foram 888 `retry_circuit` e 2 DRM. O cofre teve 7.061 URLs testadas e 208 recuperadas (2,9%): `dead_http` 164 de 3.437, `other_failure` 31 de 402, `transient` 10 de 1.632, `decoder_failure` 2 de 121, `segment_4xx` 1 de 33; `auth_required` (716), `headers_or_geo_blocked` (590), `content_invalid` (125) e `geo_blocked` (5) não devolveram nada. A estimativa [I] de 6,9% a 30% de URLs vivas escondidas não se confirmou no pool BR. Duração 2h54m (meta ≤ 9h); gate `enforcing` ok. Canais com variante ok: 25.748 na full, contra 25.801 no daily `a5bddcb1` da mesma manhã; a linha de base de 75.035 é de antes do escopo BR e não serve de comparação. O critério sai do daily de 2026-12-17, contra os 25.801.
- 2026-12-17, daily `57be9149` (04:00–05:24): 25.908 canais com variante ok no funil, contra 25.801 no daily `a5bddcb1`, com o mesmo escopo BR (+107). Meta atingida. O código entrou no `main` pelo PR #114 com o `CI ok` verde; fechada.
