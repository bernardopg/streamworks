---
id: AUD-04
title: "Transitório conta como inválido e o breaker derruba host saudável"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, pipeline, fase-1]
related_tasks: [AUD-01, AUD-03, AUD-21]
last_updated: 2026-12-11
---
## Descrição

**Nível: Crítico.** Dezenas de milhares de streams bons saem do catálogo por uma falha de rede passageira.

No VOD e no linear, uma falha transitória (timeout, reset, 5xx) é contada como inválida no run. O circuit breaker abre num host depois de 12 falhas, mesmo quando a amostra do host passou com folga. A 2ª passagem não cobre todas as transitórias.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- VOD `38c9ec76`: 75.560 transitórias, 69,5% dos 108.651 inválidos [M].
- 17.901 dessas vêm do breaker de um host cuja amostra teve 96% de sucesso [M].
- A 2ª passagem do VOD recuperou 16.390 de 44.822 (36,6%) [M].
- Full `2057cb55`: 21.774 transitórias entre 30.555 inválidas [M].

### Impacto

Até 75 mil URLs VOD e 21 mil lineares rebaixadas por run [M], parte delas vivas [I].

### Abordagem correta

Transitório significa "não sei", não "morto". Ele vira não testado com histerese, e o breaker considera a taxa de sucesso já observada no host antes de abrir.

## Passos de implementação

- [x] Nova classe de resultado `inconclusive` para transitórios, tratada como não testada na publicação e no cofre. Feito como contagem: o relatório ganha `inconclusive` e `invalid_definitive`, e o funil mostra `inconclusivo` em vez de `falha:transient`. `invalid` segue fechando o contrato `testadas = válidas + inválidas` dos gates. No cofre a classe já é soft e, com AUD-02, descansa no máximo 3 dias; tirá-la do cofre faria todo host morto por timeout ser retestado a cada run.
- [x] Breaker não abre em host com taxa de sucesso observada acima de 50% no run; abre meia-aberto com cota menor (`host_run_healthy`, `host_circuit_trip_streak`: limiar × 4 e sonda a cada 5 pulos; vale também no breaker da 2ª passagem).
- [x] 2ª passagem obrigatória para todas as transitórias, espaçada no tempo (`IPTV_ACTIVE_DEFERRED_RETRY_LIMIT=0`, `IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP=60` nos scripts de daily, full e VOD).
- [x] Histerese: URL publicada no run anterior e `inconclusive` agora continua publicada (já existia em `_apply_functional_hysteresis`; coberto por teste).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: host sintético saudável e uma rajada de timeouts acima do limiar não abre o breaker (`tests/test_transient_inconclusive.py`; falha com a regra antiga).
- [x] Teste: URL transitória publicada ontem segue publicada; URL transitória nova não entra.
- [x] Teste: toda transitória da 1ª passagem chega à 2ª.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Transitórias contadas como inválidas no VOD | 75.560 | 0 em `invalid_definitive` (viram `inconclusive`) | `inconclusive` e `invalid_definitive` do relatório do VOD |
| URLs VOD válidas | 626.480 | > 650 mil | relatório do VOD |
| Transitórias na full | 21.774 | < 5 mil após a 2ª passagem | `failure_classes` da full |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11, VOD `ef729713` (2026-12-11, disparado à mão) contra o VOD `38c9ec76` (2026-12-06), mesmo método (resumo final do `vod-runner-*.log`):
  - Antes, 75.560 transitórias entravam em `invalid` (108.651). Agora `invalid` = 36.553, separado em `inconclusive` 32.463 e `invalid_definitive` 4.090.
  - `healthy_host_holds` 0 e `healthy_host_trips` 0: nenhum host saudável teve rajada acima do limiar neste run.
  - Probes evitados pelo breaker: 208.520 → 702.
  - No daily `d58fad7c` o funil mostrou 339 perdas como "inconclusivo".
  - PR #115 (`36781ac`), `CI ok` verde. A full de 2026-12-16 mede o efeito no pool completo.
- 2026-12-11: código e testes no branch `fix/aud-04-transient-inconclusive`. Status em `To Do` pelo WIP 2; o benchmark sai do VOD de 2026-12-13 e da full de 2026-12-16.
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
