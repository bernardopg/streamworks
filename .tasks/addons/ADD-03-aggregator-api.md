---
id: ADD-03
title: "Agregador: catálogo, ficha, streams e legendas de todos os addons"
status: Done
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, control-room]
related_tasks: [ADD-02]
last_updated: 2026-12-08
---
## Descrição

O aparelho faz um pedido e o servidor consulta os addons habilitados em paralelo, com prazo por addon.

## Passos de implementação

- [x] `GET /api/addons/catalogs`, `/catalog/{addon}/{type}/{id}`, `/meta/{type}/{id}`, `/streams/{type}/{id}`, `/subtitles/{type}/{id}`. — mais `GET /api/addons/search?q=`.
- [x] Prazo por addon (5 s catálogo, 10 s streams); resposta parcial diz quais addons falharam ou estouraram o prazo. — `_fan_out`; cada resposta traz `addons[]` com o estado de cada um.
- [x] Filtro por `types` e `idPrefixes` antes de consultar; ordem do usuário preservada. — `addon_contract.supports`.
- [x] Ponte de ids: título do VOD próprio (TMDB) consultável em addons que usam `tt…` (IMDb) quando o id existir. — `?alt=` em `streams` e `subtitles`; a ficha do Cinema manda `tt…` e `tmdb:…`.
- [x] Limites: 500 itens por página, 200 streams por título, 2 MiB por resposta de addon.

## Critérios de aceite

- [x] Com um addon lento e um rápido, a resposta chega no prazo com os streams do rápido e o lento marcado. — `test_slow_addon_does_not_hold_the_answer`.
- [x] Addon que devolve lixo não derruba a agregação. — `test_streams_are_partial_when_one_addon_fails`.
- [x] Contrato das rotas coberto em `tests/test_catalog_contracts.py`, com e sem o cabeçalho do gateway. — `TestAddonRoutesContract`: toda leitura aberta na LAN e só com token de aparelho pelo gateway; escrita só com token de controle ou escopo `addons`.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-07: agregador pronto. Faltam a ponte de ids (TMDB → `tt…`) para o
VOD próprio e o contrato das rotas em `tests/test_catalog_contracts.py`; o
contrato hoje está em `tests/test_addons.py`, com e sem token de controle.
Stream `url` para a rede interna volta indisponível (`stream_url_allowed`).

2026-12-08: resta só mover o contrato das rotas para `tests/test_catalog_contracts.py`.

2026-12-08: contrato das rotas em `tests/test_catalog_contracts.py`
(`TestAddonRoutesContract`), inclusive `POST /api/addons/configure`.

2026-12-08 (validação no homelab): os prazos passaram a 8 s e 12 s. Com 5 s,
a primeira consulta a um host novo com o resolvedor frio estourava, e seis
fileiras pedidas juntas somavam cinco falhas de uma vez e pausavam o addon.
Falhas no mesmo meio minuto agora contam como uma (`FAILURE_WINDOW_SECONDS`).

2026-12-08: `streams` passou a incluir as fontes do próprio VOD para ids do IMDb (`local_streams`, ponte de `addon_export`), na frente das de addon. Testes em `tests/test_addon_export.py`.
