---
id: ADD-21
title: "AceStream e Usenet (NZB) como tipos de stream"
status: Done
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S08
tags: [addons, torrent]
related_tasks: [ADD-07, ADD-08]
last_updated: 2026-12-29
---
## Descrição

Dois tipos de stream que addons da comunidade devolvem e o contrato ainda não trata: `acestream://` (ao vivo por P2P, comum em esporte) e NZB (Usenet, resolvido por serviços debrid). Nicho; só faz sentido depois do motor de torrent (ADD-08) e dos resolvedores debrid (ADD-07).

## Passos de implementação

- [x] Contrato: reconhecer os dois tipos e marcá-los como "precisa de resolvedor" em vez de descartar.
- [x] AceStream: resolver por um motor AceStream do usuário (endereço configurável), que entrega HLS; sem motor, o stream aparece desabilitado com o motivo.
- [x] NZB: resolver pelos serviços debrid da ADD-07 que aceitam Usenet (TorBox e Premiumize).

## Critérios de aceite

- [x] Stream `acestream://` sintético toca com um motor de teste e aparece desabilitado sem ele. `apps/hub/e2e/acestream.spec.ts`.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. No CI do PR #338.
- [x] Merge no `main` com o `CI ok` verde. PR #338.

## Notas

- 2026-12-29: primeira entrega, no Hub e na PWA. Nada foi conferido contra um
  motor AceStream nem contra conta TorBox ou Premiumize reais. O app Android
  ainda não chama o resolvedor: mostra a fonte como indisponível, com o motivo.
  Essa parte segue na ADD-07, que é a dona do resolvedor no app.
