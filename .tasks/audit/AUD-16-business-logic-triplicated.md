---
id: AUD-16
title: "Lógica de negócio triplicada em Python, TypeScript e Kotlin"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-3]
related_tasks: [AUD-06, AUD-39]
last_updated: 2026-12-27
---
## Descrição

**Nível: Alto.** Cada regra de categorização exige três PRs, e os clientes divergem em silêncio.

`Categorizer.kt` (483 linhas, "porte de `_CATEGORY_MAP`"), `ChannelGrouping.kt` (734 linhas, regexes copiadas), `ChannelFamilies.kt`, `M3uParser` e `SourcesLoader` reimplementam o Python. O Hub refaz parte em `lib/groups.ts`, `country.ts` e `brandList.ts`.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Arquivos citados em `apps/android` e `apps/hub/src/lib` [M].
- Só o contrato de addons tem vetores compartilhados (`tests/fixtures/addons/`) [M].

### Impacto

Divergência entre clientes a cada mudança de regra [M].

### Abordagem correta

O servidor entrega taxonomia, grupos e nomes prontos no contrato v3. A lógica no cliente fica só para o modo standalone, coberta por vetores compartilhados.

## Passos de implementação

- [x] Inventário de cada regra duplicada e de quem a usa.
- [x] Mover para o contrato v3 o que o cliente hoje calcula. Cards por país, chaves, nomes, marcas e abas chegam prontos: 0 card misto em 5.646 no run `aa2266cb`.
- [x] Vetores de teste compartilhados para o que continuar no cliente.
- [x] Remover o código duplicado quando o v3 estiver em uso. O Hub perdeu a separação por país. No Android a montagem só roda sem servidor.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste de contrato com vetores compartilhados nos três lados.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Linhas de regra duplicada nos clientes | > 1.200 só no Kotlin | só o standalone, coberto por vetores | `wc -l` + inventário |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui. Hub: 333 para 260 linhas; Android com servidor não monta catálogo; sem servidor: 1.700, cobertas por vetores (run `aa2266cb-b983-42e9-b224-01a059ab54d6`).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Hub: lint, typecheck, `test:coverage` e build.
- [x] Merge no `main` com o `CI ok` verde (PR #292, `2d48d571`).

## Notas

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-27: inventário em [duplicated-rules.md](../../docs/architecture/duplicated-rules.md).
  `tools/gen_catalog_parity_fixture.py` gera `tests/fixtures/catalog_parity.json` a
  partir do `ChannelStore.refresh()` e do parser de produção; leem a fixture
  `test_catalog_parity.py`, `CategorizerTest.kt`, `M3uParserTest.kt`, `country.test.ts`
  e `groups.test.ts`. Oito divergências do Android corrigidas e um defeito do
  servidor (logo de fonte fora do perfil no Destaque). Linhas nos nove arquivos dos
  clientes: 2.013 antes, 2.033 depois. O código só sai quando o v3 cobrir o modo
  com servidor; o standalone fica, agora coberto por vetores.
