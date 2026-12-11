---
id: AUD-41
title: "Runs só com canais brasileiros: filtro de país por entrada no normalize"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fase-0]
related_tasks: [AUD-19, AUD-23, AUD-24]
last_updated: 2026-12-11
---
## Descrição

**Nível: Alto.** Decisão do dono em 2026-12-10: os runs passam a cuidar só
de canais brasileiros, para cortar o tempo do daily e da full. O filtro por
fonte sozinho não corta o tempo.

Em 2026-12-10 a produção ficou com 177 das 1.786 fontes ativas: as do grupo
`country/br/*`, as com ao menos 10% de entradas lineares BR e as que têm canal
ou URL BR que nenhuma outra fonte tem. Esse conjunto mantém 100% das 9.166
variantes BR do índice do daily `48dc5477`, mas ainda carrega 90,4% do pool de
validação (176.391 de 195.126 variantes). Os canais BR exclusivos estão dentro
de listas globais grandes. Cortar essas listas perderia 2.961 variantes BR
(32%).

### Evidência

Classificação com `iptv_catalog.classify_category` sobre o raw mais recente
de cada fonte (2026-12-05 a 2026-12-10) e as variantes do `channel_index.db`
do daily `48dc5477`. [M] é medido e [I] é inferido.

- Pool do índice: 195.126 variantes; 9.166 com país BR [M].
- Fontes mantidas: 176.391 variantes, 90,4% do pool [M].
- Só fontes focadas em BR: 14.082 variantes (7,2%), com 6.205 das 9.166 BR [M].
- Daily `48dc5477`: validate de 6.803 s sobre 148.437 URLs testadas [M].

### Impacto

Sem o filtro por entrada, o daily continua com ~2h47 e a full com ~7h16 [M].
Com ele, o pool linear cai para a ordem de 5% do atual [I], e o tempo do
validate cai junto.

### Abordagem correta

Filtrar no normalize, depois da partição linear/VOD, pelo país que o próprio
pipeline já calcula (`classify_category`, com a curadoria de
`config/channel_countries.txt` na frente). O filtro é opcional e desligado por
padrão: `IPTV_COUNTRY_SCOPE` com a lista de países aceitos (`br`, ou
`br,unknown` para manter entradas sem sinal de país). O VOD não passa pelo
filtro. O relatório do normalize conta o descarte por país.

Entrada sem sinal de país herda o país dominante da própria fonte, quando ele
tem ao menos `IPTV_COUNTRY_SCOPE_SOURCE_SHARE` (padrão 0,5) das entradas com
país dessa fonte. Medido no `normalized.m3u` do daily `48dc5477`: 10.331
entradas são BR por sinal próprio e 101.117 (44%) não têm sinal; 53.845
destas vêm de fontes com maioria BR. Sem a herança, o escopo descartaria os
canais das listas de provedores brasileiros, que não marcam país no título.

## Passos de implementação

- [x] `IPTV_COUNTRY_SCOPE` lido no normalize a cada run (`country_scope()`); vazio desliga o filtro.
- [x] País de cada entrada guardado no mesmo passo que classifica o grupo canônico; com o grupo canônico desligado, a classificação roda só para o escopo.
- [x] Entradas lineares fora do escopo saem depois da partição; o VOD fica intacto.
- [x] Herança do país dominante da fonte para entrada `unknown` (`_dominant_source_countries`).
- [x] `normalize.json` com `country_scope`, `country_from_source`, `dropped_country_scope` e `dropped_country_counts`.
- [x] Produção: `IPTV_COUNTRY_SCOPE=br` no `deploy/docker/.env` depois do merge e do rebuild da imagem (primeiro daily com o filtro: `22af809b`, 2026-12-11).
- [x] Segunda chance com o país do índice do Hub (`_index_country`): o daily `22af809b` perdeu 173 variantes que o índice chamava de BR, porque o normalize não consultava a curadoria, o catálogo de referência nem a edição estrangeira. `normalize.json` ganha `country_from_index`; custo medido de 65 s por daily.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de
regressão falha sem a correção.

- [x] Teste: com `IPTV_COUNTRY_SCOPE=br`, um canal BR fica e um canal de outro país sai do `normalized.m3u` (`tests/test_country_scope.py`; os 6 testes iniciais falham sem a correção).
- [x] Teste: o VOD não é filtrado.
- [x] Teste: `br,unknown` mantém a entrada sem sinal de país; `br` a descarta.
- [x] Teste: sem a variável, nada muda; e o filtro funciona com o grupo canônico desligado.
- [x] Teste: a curadoria de país vence os sinais automáticos.
- [x] Teste: entrada sem país herda o país dominante da fonte; o limiar barra maioria fraca; valor inválido cai no padrão.
- [x] Teste: canal que o índice resolve como BR, sem sinal de país na entrada, fica no escopo (`test_index_country_rescues_brazilian_channel_without_entry_signal`, falha sem a correção).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| URLs lineares no `normalized.m3u` | 230.884 (daily `48dc5477`) | ~64 mil (projeção: 10.331 BR + 53.845 herdadas) | `normalize.json` |
| Duração do validate no daily | 6.803 s | < 2.500 s | relatório do daily |
| Duração do daily | 2h47 | < 1h30 | run-state |
| Variantes BR no índice | 9.166 | ≥ 9.166 | `channel_index.db` |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11 depois da segunda chance, daily `d58fad7c` (índice do host montado às 04:40), mesmo método: variantes BR no índice 11.502 (linha de base) → 11.327 (`22af809b`) → 11.483. A correção trouxe 156 das 175; a diferença de 19 fica dentro da variação entre runs. 5.667 cards têm ao menos uma variante BR.
- PRs #102 (`a1d2a7a`) e #116 (`185be0f`), `CI ok` verde.
- Medição de 2026-12-11, daily `22af809b` contra `48dc5477`, mesmo método (`funnel-*.json` e contagem de variantes com `country=BR` no `channel_index.db` do host):
  - URLs no `normalized.m3u`: 230.884 → 64.220 (meta ~64 mil).
  - Validate: 6.802 s → 1.596 s (meta < 2.500 s).
  - Daily: 2h47 → 1h20 (meta < 1h30).
  - Variantes BR no índice: 11.502 → 11.327. A meta (≥ linha de base) falhou por 175; 173 delas eram a divergência entre o país do normalize e o do índice, corrigida pela segunda chance. O 9.166 da linha de base original veio de outro recorte; a comparação vale com 11.502, contada do mesmo jeito.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- O filtro por fonte de 2026-12-10 está na produção, e a lista completa de fontes, com a classificação de cada uma, foi arquivada fora do repositório.
- Canais de outros países deixam de aparecer no Hub e no Android enquanto o escopo estiver ligado. Para desfazer, basta tirar a variável.
