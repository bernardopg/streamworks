---
id: AUD-32
title: "Addons não acrescentam título tocável e são agregados no host"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, addons, fase-2]
related_tasks: [ADD-07, ADD-08, AUD-26, AUD-39]
last_updated: 2026-12-27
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

- [x] Cliente chama os addons direto só sem servidor (Android). Com servidor a agregação
      fica no host, por decisão medida (Notas, 2026-12-27).
- [x] Ponte IMDb por tabela indexada (não `LIKE` sobre JSON), com ano (AUD-26).
- [x] Marcar ou esconder título de addon sem fonte tocável (servidor, Hub e Android).
- [x] Medir títulos ganhos via addon no `funnel.json`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste com addon sintético local (servidor HTTP com manifest Stremio): o cliente lista e
      recebe os streams tocáveis sem passar pelo host
      (`LocalAddonBackendTest.installsBrowsesAndSortsStreamsLikeTheServer`).
- [x] Teste: `keys_for_imdb` usa índice (EXPLAIN QUERY PLAN sem SCAN).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Títulos tocáveis ganhos via addon | ~0 [I] | medido por run | `funnel.json` |
| CPU do host por pedido de catálogo de addon | ~43 ms sem cache; 2,4 ms em cache | mantida; a meta era 0 com o cliente direto | `process_time` no contêiner do host |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde. PR #288.

## Notas

- 2026-12-27, ponte medida numa cópia das 45.622 fichas reais, 20 ids: de
  112 ms para 0,19 ms por consulta, com os mesmos resultados. O índice
  `meta_imdb` leva 0,2 s para nascer e ocupa 836 KiB. A consulta não pode ter
  `ORDER BY key`: com ele o SQLite escolhe a chave primária e varre o tipo.
- 2026-12-27, títulos do Cinemeta que tocam pela casa (50 primeiros de cada
  fileira, catálogo de 24/12): 45 filmes e 48 séries. A premissa de "ganho de
  cerca de zero" valia antes das fichas de AUD-07 e AUD-26; o que faltava era
  dizer no cartão o que toca (`source` em `docs/architecture/addons.md`).
- 2026-12-27, medida por run: seção `addons` do funil do VOD
  (`docs/operations/docker-local.md`). `ganhos_via_addon` conta o título que
  alguém abriu, a casa não tem e um addon entregou tocável; é um piso, porque
  perguntar por todos custaria um pedido por título. Primeiro valor real
  depois do deploy.

- 2026-12-27, cartão do Android: o app descartava o `source` da resposta; agora
  mostra "No catálogo" e "Sem fonte" no celular e na TV, com o texto também no
  leitor de tela. Sem servidor, decide pelos manifestos ligados.
- 2026-12-27, CPU no host de publicação (`process_time`, 40 repetições por caso com
  três addons sintéticos em memória, mais 4 leituras de um catálogo público real):
  | Pedido | Sem cache | Em cache |
  |---|---|---|
  | Catálogo, 100 títulos | 10,3 ms, mais ~38 ms de TLS e DNS num catálogo real | 2,4 ms |
  | Streams, 3 addons | 17,6 ms, sem contar a rede | 7,7 ms |

  O cache vale de 15 min a 1 h. Em 47 min de janela do `route_latency` não houve
  pedido de addon. Decisão: a agregação fica no host. O cliente direto levaria a URL
  do addon, que pode ter token, para cada aparelho, e perderia o cache comum e a marca
  de origem, para poupar milissegundos. Registrada na decisão 3 de
  [addons.md](../../docs/architecture/addons.md).

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
