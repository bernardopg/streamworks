---
id: AUD-06
title: "Dois catálogos com taxonomias diferentes nos clientes"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, delivery, fase-2]
related_tasks: [AUD-39, CAT-02, AUD-16]
last_updated: 2026-12-27
---
## Descrição

**Nível: Crítico.** O mesmo canal aparece em abas e contagens diferentes conforme o aparelho, contra a decisão de 2026-12-09 de abas como filtros da API.

O Hub lê o `channel_index`, com gêneros (`abertos`, `filmes`, `series`...), 118 mil cards e todas as URLs. O Android lê o ChannelStore, com 12 slugs antigos (`destaque`, `filmes-series`, `todos`...) e 46 mil canais cortados por orçamento. O host mantém os dois em RAM.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `control_room_server.py:6928` serve categorias do índice para o Hub [M].
- Android: 46.006 canais em 41 MiB, orçamento `MOBILE_CATALOG_BUDGET_BYTES` [M].
- Host: 613 MiB só do índice, mais o ChannelStore e até 2 gerações do v2 (`:3280`) [M].

### Impacto

29 mil canais funcionando a menos no Android que no Hub [M]; RAM dobrada no host [M].

### Abordagem correta

Um contrato só (v3, AUD-39), gerado do índice. As abas vêm do manifesto como objetos de filtro, e nenhum cliente embute taxonomia.

## Passos de implementação

- [x] Hub lê as abas de `/api/categories`, do índice, no mesmo formato de `tabs`.
- [x] Android lê as abas do manifesto v3 (com CAT-02).
- [x] Com índice publicado, as rotas de cliente leem o índice. O ChannelStore atende `/api/play`, o v1, o v2 e instalações sem índice, e sai da memória quando fica ocioso.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste de contrato: Hub e Android produzem as mesmas abas e contagens a partir dos mesmos vetores.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Canais funcionando no Android | 46.006 | igual ao Hub (~75 mil) | diagnóstico do app |
| Catálogos em RAM no host | 2 (+ gerações v2) | 1 | RSS do control-room |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).

- 2026-12-27: `test_vectors` confere que as abas do v3 são as de
  `/api/categories`, e `CatalogV3Test` confere que o app usa as do mesmo vetor.
  A exceção é "Em Destaque", que cada cliente monta com até 24 cards. O v3 leva
  todos os cards do índice (7.035 no run `aa2266cb`), então o Android vê os
  mesmos canais que o Hub.
- O control-room do host ocupa 133 MiB, contra 613 MiB só do índice na linha de
  base. O v2 é montado só se um aparelho antigo o pediu nos últimos 30 dias
  ([AUD-53](AUD-53-v2-warmup-slow.md)).
