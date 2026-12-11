---
id: AUD-21
title: "1ª passagem perde 1 em cada 3 transitórios e o timeout corta a cauda"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fase-1]
related_tasks: [AUD-04, AUD-05]
last_updated: 2026-12-11
---
## Descrição

**Nível: Alto.** Milhares de URLs lentas mas boas são reprovadas por timeout fixo.

A 2ª passagem recupera cerca de um terço das transitórias, sinal de que a 1ª reprova cedo demais. O p95 do probe ativo é igual ao teto de 14 s: o timeout corta a cauda dos hosts lentos.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- 2ª passagem: 2.069 de 6.367 recuperadas no daily (32,5%), 8.812 de 30.586 na full (28,8%) [M].
- Restam 2.938 transitórias no daily com um único retry [M].
- p95 do probe ativo = 14.024 ms, igual ao teto de 14 s [M].

### Impacto

Cerca de 2,9 mil URLs por daily e mais na full [M].

### Abordagem correta

Timeout adaptativo por host (p95 observado do host mais folga, com teto) e uma 3ª tentativa espaçada em minutos.

## Passos de implementação

- [x] Medir latência por host no run e derivar timeout por host com teto configurável (`adaptive_host_timeout`: p95 × 1,5 + 2 s, entre o timeout da retentativa e `IPTV_ACTIVE_ADAPTIVE_HOST_TIMEOUT_MAX`).
- [x] 3ª tentativa para o que segue transitório, depois de um intervalo mínimo (`IPTV_ACTIVE_THIRD_PASS*`, ligada nos scripts com 120 s de intervalo e 900 s de orçamento).
- [x] Relatório: recuperadas em cada passagem (`deferred_retries_recovered`, `third_pass_attempted`, `third_pass_recovered`).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: host sintético com resposta em 15 s passa com timeout adaptativo e falha com o fixo de 14 s (`tests/test_adaptive_retry.py`).
- [x] Teste: a 3ª tentativa respeita o intervalo mínimo e o orçamento de tempo do run.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Transitórias restantes no daily | 2.938 | < 1.000 | `failure_classes` |
| p95 do probe ativo | 14.024 ms (no teto) | abaixo do teto do host | `validation_stages` |
| Duração do validate | 6.803 s | ≤ 7.500 s | relatório do daily |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11, VOD `ef729713` (2026-12-11, disparado à mão) contra o VOD `38c9ec76` (2026-12-06), mesmo método (resumo final do `vod-runner-*.log`):
  - 2ª passagem: 44.822 tentadas e 16.390 recuperadas (36,6%) → 18.870 e 12.081 (64,0%).
  - 3ª passagem: 6.789 tentadas, 3.197 recuperadas (47,1%); não existia antes.
  - Daily `d58fad7c`: 2ª passagem recuperou 103 de 475, 3ª recuperou 9 de 348.
  - PR #118 (`83de10c`), `CI ok` verde.
- 2026-12-11: código e testes no branch `fix/aud-21-adaptive-retry`. A 3ª passagem fica desligada no código para não mudar execuções manuais e testes; os scripts de produção a ligam.
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
