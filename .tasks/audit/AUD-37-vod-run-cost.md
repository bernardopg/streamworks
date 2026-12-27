---
id: AUD-37
title: "Custo do run VOD e artefatos redundantes"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Low
milestone: M13
sprint: S00
tags: [audit, baixo, vod, fase-3]
related_tasks: [PIPE-01, AUD-01]
last_updated: 2026-12-27
---
## Descrição

**Nível: Baixo.** Custo alto sem efeito visível no resultado, mas que limita a cadência do VOD.

O VOD leva 6h46 e soma 48,3 h de preflight HTTP. Toda semana vão 469 MB de `vod.db` e 312 MB de `vod.m3u` redundante para o host, que guarda 3 snapshots.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Run `38c9ec76`: 6h46, RSS de 8,7 GB, 48,3 h somadas de preflight [M].
- 469 MB de `vod.db` mais 312 MB de `vod.m3u` por publicação [M].

### Impacto

Cerca de 2,3 GB no host só com VOD; janela de domingo ocupada por quase 7 h [M].

### Abordagem correta

Publicar só o banco (o M3U sai sob demanda) e reduzir o preflight com cache por título, depois das correções de volume.

## Passos de implementação

- [x] `vod.m3u` fora do snapshot publicado: o host recebe só banco e manifesto.
- [x] ~~Cache de válido por título com TTL adaptativo (como AUD-22).~~ Dispensado: com a amostra por domínio, o run testa 2.293 endereços em 25 minutos.
- [x] Enxugar o `vod.db`: colunas que ninguém lê, índices repetidos e espaço vazio.
- [x] Medir de novo depois de AUD-01 e AUD-04, que mudam o volume testado.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] ~~Teste: a exportação M3U sob demanda é idêntica ao arquivo atual.~~ Não se aplica: a lista não pode ser refeita a partir do banco (nota de 2026-12-26). No lugar, `test_published_database_carries_no_dead_weight` e `test_item_id_finds_the_url_without_an_index_of_urls`.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Duração do VOD | 6h46 | ≤ 5h com o volume corrigido | run-state do VOD |
| Bytes publicados por VOD | 781 MB | < 500 MB | `du` do snapshot |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).

- 2026-12-26: medido que `vod.m3u` não pode ser refeito a partir do `vod.db`: o banco guarda uma linha por URL, títulos tratados e só parte dos atributos. A lista continua na máquina de cálculo. O snapshot do VOD já ia ao host só com banco e manifesto; a cópia que sobrava era a do espelho `playlists/current/`, com 496 MB, que nenhum cliente lê.

- 2026-12-27, run VOD `3c53e556`, medido com o volume corrigido: 24 min 53 s de
  ponta a ponta (meta ≤ 5 h, atingida). Foram 1.313.550 endereços, 2.293 testados
  e o resto aceito por amostra do domínio. Ao host foram só banco e manifesto,
  858 MiB: a meta de 500 MB não foi atingida, porque o banco cresceu de 469 MB
  para 900 MB com o catálogo. Pouco mais da metade é a tabela `items`; o resto
  são índices. O cache por título perdeu a razão de ser com a amostra por
  domínio.

- 2026-12-27: `vod.db` de 899,8 MB para 468,2 MB (48% menor), com o banco refeito
  duas vezes a partir da mesma lista do run `3c53e556`, com o código antigo e o
  novo. Itens, séries, títulos e etiquetas saíram idênticos, e 18 consultas da
  API deram a mesma resposta. O que saiu: o índice de endereços (o `id` já é o
  hash da URL), os episódios nos índices de título, três colunas sem leitor, o
  `tvg-id` que não é do IMDb e o espaço vazio das páginas (`VACUUM INTO`).
  Falta medir a publicação do próximo run de VOD.
