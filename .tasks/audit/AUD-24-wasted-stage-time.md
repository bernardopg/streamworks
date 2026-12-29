---
id: AUD-24
title: "Tempo gasto à toa em merge, normalize e perfis"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, pipeline, fase-3]
related_tasks: [PIPE-02, PIPE-07]
last_updated: 2026-12-28
---
## Descrição

**Nível: Médio.** O daily leva quase três horas, e parte do tempo vai para trabalho repetido.

O merge do daily leva 2,7× o da full com o mesmo volume, o normalize 1,8×. O `catalog.db` tem 15,8 GB e recebe ingest de 693 mil entradas por run. `build_profiles` reparseia a playlist inteira para cada um dos 41 perfis.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Merge: 1.384 s no daily contra 511 s na full; normalize: 796 s contra 445 s [M].
- `catalog.db` local com 15,8 GB [M].
- `src/iptv_pipeline.py:11099` reparseia por perfil [M].

### Impacto

~20 min a mais por daily [M]; contenção no catálogo é a causa provável [I].

### Abordagem correta

Medir antes de mexer: perfil de I/O do merge, retenção e compactação do catálogo, parse único compartilhado pelos perfis.

## Passos de implementação

- [x] Perfilar o merge do daily com o catálogo real (I/O e locks do SQLite). Com o escopo BR o merge caiu para 505 s, dos quais 382 s são `merge.catalog_persist`.
- [x] Retenção e `VACUUM` incremental do `catalog.db` (ligado à PIPE-07). Parte feita: `catalog-prune` agora remove variantes e streams sem fato na janela (`_prune_orphan_streams`); a retenção diária já roda a poda com `VACUUM`.
- [x] `build_profiles` com um parse único e filtros em memória (`parsed_cache`; a entrada que entra no perfil vira cópia antes de qualquer mutação).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: `build_profiles` chama o parser uma vez para N perfis (`tests/test_profiles_single_parse.py`; falha sem a correção).
- [x] Teste: a saída dos perfis é idêntica antes e depois (fixture sintética: `group_by` e a nota por slug não vazam para o perfil seguinte; os 41 perfis reais deram saída idêntica, fora o carimbo de data e run).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Merge do daily | 1.384 s | ≤ 600 s | relatório do daily |
| Normalize do daily | 796 s | ≤ 450 s | idem |
| Profiles | 449 s | ≤ 120 s | idem |
| `catalog.db` | 15,8 GB | < 5 GB | `du` |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11. Daily `48dc5477` (sem escopo BR) contra `d58fad7c` (com escopo BR), relatório do daily: merge 1.384 s → 505 s e normalize 796 s → 209 s, já dentro da meta; profiles 449 s → 157 s; `catalog.db` 17 GB.
- `build_profiles` nos 41 perfis reais, `functional.m3u` e `normalized.m3u` de `d58fad7c`, nesta máquina: 314 s → 83 s, com saída idêntica. O parse repetido era 75% do tempo.
- `catalog.db`: 7.188.931 variantes, 2.488.267 sem fato em run mantido. A poda nova tira essas linhas; o resto do tamanho vem da janela de 10 runs (`stream_origins`) e de 60 runs (`validation_results`) com o VOD de 2,47 M entradas antes do escopo BR, que sai da janela sozinho.
- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-16: volta para To Do para liberar o WIP do S00 (AUD-52 e AUD-56 em andamento). Nada parado no meio: o que foi feito está no `main` e segue valendo; faltam a retenção com `VACUUM` incremental do `catalog.db` e a medição final.

- 2026-12-27, daily `aa2266cb`: merge 337 s, normalize 95 s e perfis 12 s, dentro das metas de 600, 450 e 120 s.
- 2026-12-27, `catalog.db`: estava em 8,3 GB. Runs VOD antigos tinham mais da metade das validações da janela de 60 runs, que nenhuma série lê. Com eles só na janela curta, a poda numa cópia do banco de produção foi de 8,30 GB para 3,78 GB em 375 s, de 4,39 para 0,55 milhão de variantes, sem referência quebrada. A primeira tentativa passou de 30 minutos: cada variante apagada varria tabelas sem índice atrás de referências. Falta ver o mesmo na retenção das 09:00 e no merge seguinte.

- 2026-12-28, daily `06afad3f`, mesmo relatório da linha de base: merge 308 s,
  normalize 101 s, perfis 22 s (com 41 perfis) e `catalog.db` com 3,8 GB depois
  da retenção. As quatro metas foram batidas.
