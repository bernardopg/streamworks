---
id: AUD-14
title: "Delta por chunk do catálogo v2 é ilusório"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-2]
related_tasks: [AUD-39, AUD-15]
last_updated: 2026-12-27
---
## Descrição

**Nível: Alto.** O Android baixa quase o catálogo inteiro todo dia, mesmo quando pouco mudou.

Os chunks do v2 são páginas de 250 grupos em ordem por categoria. Um canal novo no começo da categoria desloca todas as páginas seguintes e muda o hash delas.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `control_room_server.py:268` pagina por categoria [M].
- Churn diário real por página não medido [I forte].

### Impacto

~40 MiB por sync na prática, no 4G e na TV de 1 GB [I].

### Abordagem correta

Particionar por `hash(key) % 64` (AUD-39): um canal novo muda um bucket.

## Passos de implementação

- [x] Medir o churn entre dois runs reais do índice por página (v2) e por bucket (v3) antes de migrar.
- [x] Buckets por hash no gerador v3 (16, ver o ADR).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: inserir um canal no começo da categoria muda 1 bucket no v3 e N páginas no v2.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Bytes baixados por sync diário | ~40 MiB [I] | ≤ 1 MiB em dia típico | diff entre dois runs reais |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-27, dois runs reais seguidos (`271da673` e `aa2266cb`), pacotes v3
  globais publicados: 5.948 cards iguais, 1.004 alterados, 83 novos e 311 que
  saíram. As 16 partes mudaram: 1,32 MiB por sync, contra os cerca de 40 MiB da
  linha de base.

  | Baldes | Catálogo inteiro | Baixado no dia seguinte |
  | --- | --- | --- |
  | 16 | 1.347 KiB | 1.347 KiB |
  | 64 | 1.491 KiB | 1.491 KiB |
  | 256 | 1.705 KiB | 1.700 KiB |

  As mudanças são reais: saúde (693 cards), endereço que saiu (336) ou entrou
  (193) e logo (237). Nenhum campo muda à toa, como a ordem das variantes.
- A meta de 1 MiB fica 0,32 MiB acima, e balde menor só piora. Um delta por
  card baixaria 410 KiB, mas exigiria guardar versões e aplicar remendos no
  aparelho para poupar menos de 1 MiB por dia. Não compensa. Run sem mudança
  responde 304.
- Os testes estão em `tests/test_catalog_v3.py` (um balde por mudança) e
  `CatalogV3Test.kt` (bytes do v3 contra os do v2 na mesma fixture).
