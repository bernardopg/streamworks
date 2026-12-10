---
id: AUD-32
title: "Addons não acrescentam título tocável e são agregados no host"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, addons, fase-2]
related_tasks: [ADD-07, ADD-08, AUD-26, AUD-39]
last_updated: 2026-12-10
---
## Descrição

**Nível: Médio.** Os addons instalados enchem as fileiras do Cinema com títulos que não tocam e pesam no host a cada pedido.

Os 3 addons instalados são Cinemeta (catálogo e ficha, sem stream), OpenSubtitles v3 (legendas) e WatchHub (só links externos). Não existe resolvedor de `infoHash` (ADD-07 e ADD-08 em aberto). Um título do Cinemeta só toca pela ponte IMDb para o VOD próprio, que depende das fichas (AUD-07, AUD-26). O host consulta todos os addons em paralelo a cada pedido, com prazo de 8 s para catálogo e 12 s para stream.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `addons.db` do host com 3 addons e `addon_lists.db` com 0 listas [M].
- `src/addon_hub.py:35-36`: prazos de 8 s e 12 s; cache de stream de 5 a 60 min [M].
- `src/addon_export.py:503-511`: ponte por IMDb; `keys_for_imdb` faz `LIKE` sobre o JSON de 64 MB [M].

### Impacto

Ganho de cerca de zero títulos tocáveis [I forte]; fileiras com títulos sem fonte misturados ao VOD próprio [I].

### Abordagem correta

O cliente chama o addon direto (o protocolo exige CORS), e o host guarda só a lista instalada e converte legenda. Fileira de addon só mostra título com fonte tocável, ou marca "sem fonte".

## Passos de implementação

- [ ] Cliente (Hub e Android) chama os addons direto; agregação no host fica opcional.
- [ ] Ponte IMDb por tabela indexada (não `LIKE` sobre JSON), com ano (AUD-26).
- [ ] Marcar ou esconder título de addon sem fonte tocável.
- [ ] Medir títulos ganhos via addon no `funnel.json`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste com addon sintético local (servidor HTTP com manifest Stremio): o cliente lista e toca sem passar pelo host.
- [ ] Teste: `keys_for_imdb` usa índice (EXPLAIN QUERY PLAN sem SCAN).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Títulos tocáveis ganhos via addon | ~0 [I] | medido por run | `funnel.json` |
| CPU do host por pedido de catálogo de addon | não medida | 0 (cliente direto) | `route_latency` |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
