---
id: ADD-03
title: "Agregador: catálogo, ficha, streams e legendas de todos os addons"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, control-room]
related_tasks: [ADD-02]
last_updated: 2026-12-06
---
## Descrição

O aparelho faz um pedido e o servidor consulta os addons habilitados em paralelo, com prazo por addon.

## Passos de implementação

- [ ] `GET /api/addons/catalogs`, `/catalog/{addon}/{type}/{id}`, `/meta/{type}/{id}`, `/streams/{type}/{id}`, `/subtitles/{type}/{id}`.
- [ ] Prazo por addon (5 s catálogo, 10 s streams); resposta parcial diz quais addons falharam ou estouraram o prazo.
- [ ] Filtro por `types` e `idPrefixes` antes de consultar; ordem do usuário preservada.
- [ ] Ponte de ids: título do VOD próprio (TMDB) consultável em addons que usam `tt…` (IMDb) quando o id existir.
- [ ] Limites: 500 itens por página, 200 streams por título, 2 MiB por resposta de addon.

## Critérios de aceite

- [ ] Com um addon lento e um rápido, a resposta chega no prazo com os streams do rápido e o lento marcado.
- [ ] Addon que devolve lixo não derruba a agregação.
- [ ] Contrato das rotas coberto em `tests/test_catalog_contracts.py`, com e sem o cabeçalho do gateway.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
