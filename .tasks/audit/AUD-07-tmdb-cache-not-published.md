---
id: AUD-07
title: "Fichas TMDB não chegam ao host de publicação"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, vod, fase-0]
related_tasks: [AUD-25, AUD-09]
last_updated: 2026-12-11
---
## Descrição

**Nível: Crítico.** Todo o enriquecimento feito desde 2026-12-05 é invisível para o usuário.

A ficha dos títulos fica em `data/cache/vod_metadata.db`, fora do snapshot. `publish_to_host.sh` não copia esse arquivo, então o host serve um cache parado na data da migração do cálculo para o laptop.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `tools/ci/publish_to_host.sh` não cita `vod_metadata.db` (cabeçalho, linhas 29-31) [M].
- Host: 59 MB e 17.430 fichas de filme, de 2026-11-29. Local: 63,9 MB e 19.620 fichas, de 2026-12-07 [M].

### Impacto

2.190 fichas de filme a menos no app, e a diferença cresce a cada enrich [M].

### Abordagem correta

Publicar o cache de fichas de forma atômica logo depois do enrich, como os outros artefatos do run.

## Passos de implementação

- [x] `publish_to_host.sh` (bloco 5d) copia o `vod_metadata.db` quando ele ou o `-wal`
      mudaram desde a última publicação (carimbo `data/cache/.vod_metadata.published` com o
      mtime copiado), para `.incoming-meta/` no host e troca por `mv`. Vai em todo ciclo do
      timer, então chega minutos depois do enrich.
- [x] Cópia pela API de backup online do SQLite (`sqlite3.Connection.backup`), em modo
      `DELETE`; no host o rename apaga o `-wal` e o `-shm` do banco anterior, para o banco
      novo nunca herdar WAL alheio.
- [x] Expor a contagem de fichas e a data do cache no card "Versões" da aba Operações (`_vod_metadata_summary`; linha "Fichas do Cinema" e aviso quando o cache falta no host).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] `test_publish_ships_vod_metadata_cache_when_it_changes` (`tests/test_deploy_host.py`):
      roda o `publish_to_host.sh` contra diretórios locais; o cache chega, sem WAL, sem
      `-wal`/`-shm` velhos, não é recopiado sem mudança e uma ficha nova vai no ciclo
      seguinte. Falha sem a correção.
- [x] `test_publish_keeps_host_cache_when_copy_fails`: banco local corrompido não toca o
      cache do host nem grava o carimbo.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Fichas de filme no host | 17.430 (2026-11-29) | igual ao local no mesmo dia | `sqlite3 -readonly` nos dois lados |
| Atraso entre enrich e host | ∞ (nunca chega) | ≤ 10 min | mtime nos dois lados |

- [x] Medido em 2026-12-10, com `sqlite3 -readonly` nos dois lados: antes, o host tinha o
      cache de 2026-11-29 (59 MB, 17.430 fichas de filme); depois do primeiro ciclo do
      publish com o bloco 5d (18:26:49), host e cálculo têm o mesmo banco (63,9 MB, 23.870
      entradas de filme e 9.120 de série na tabela `meta`), em modo `delete`. O publish roda
      a cada 5 min, então o atraso entre enrich e host fica abaixo de 10 min.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Nova medição em 2026-12-11, depois do VOD `ef729713`, mesmo método: 20.776 fichas de filme e 9.748 de série no cálculo e no host, iguais. O cache chegou ao host 7 s depois do fim do enrich (mtime 09:28:47 no cálculo, 09:28:55 no host).
- Card "Versões": linha "Fichas do Cinema" com filmes, séries e idade do cache, e aviso de divergência quando o host não tem o cache.
- 2026-12-10: implementada no branch `fix/aud-07-vod-metadata-publish`. O timer de publicação
  roda o script do checkout de trabalho (defeito da AUD-13), então o bloco novo rodou na
  produção antes do merge; o checkout voltou ao `main` logo depois. A contagem de fichas
  e a data do cache no card "Versões" ficam para a AUD-33, que reescreve o que a aba
  Operações lê do host.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
