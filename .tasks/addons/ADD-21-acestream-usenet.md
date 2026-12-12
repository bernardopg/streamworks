---
id: ADD-21
title: "AceStream e Usenet (NZB) como tipos de stream"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S08
tags: [addons, torrent]
related_tasks: [ADD-07, ADD-08]
last_updated: 2026-12-12
---
## Descrição

Dois tipos de stream que addons da comunidade devolvem e o contrato ainda não trata: `acestream://` (ao vivo por P2P, comum em esporte) e NZB (Usenet, resolvido por serviços debrid). Nicho; só faz sentido depois do motor de torrent (ADD-08) e dos resolvedores debrid (ADD-07).

## Passos de implementação

- [ ] Contrato: reconhecer os dois tipos e marcá-los como "precisa de resolvedor" em vez de descartar.
- [ ] AceStream: resolver por um motor AceStream do usuário (endereço configurável), que entrega HLS; sem motor, o stream aparece desabilitado com o motivo.
- [ ] NZB: resolver pelos serviços debrid da ADD-07 que aceitam Usenet.

## Critérios de aceite

- [ ] Stream `acestream://` sintético toca com um motor de teste e aparece desabilitado sem ele.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.
