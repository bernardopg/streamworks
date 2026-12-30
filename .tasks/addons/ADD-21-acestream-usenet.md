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
last_updated: 2026-12-30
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

- 2026-12-30, PR #353. O teste de cancelamento Android agora controla a
  entrega da credencial e da resposta HTTP. A versão anterior falhou na
  431ª repetição local. A correção passou em 1.000 repetições e nos 12
  testes de `AddonResolutionTest`. O motor é simulado e a prova com motor
  real continua pendente. [Registro do teste](../testing/BUGS.md#o-teste-de-cancelamento-do-acestream-podia-esperar-uma-retomada-inexistente).

- 2026-12-29: primeira entrega, no Hub e na PWA. Nada foi conferido contra um
  motor AceStream nem contra conta TorBox ou Premiumize reais.
- 2026-12-29: Android e TV resolvem NZB e pedem confirmação antes de abrir AceStream. A troca automática pula o motor e a saída pede a parada da sessão. Falta validar com o controle físico e motor real.
- 2026-12-29, revisão independente do Android. Corrigidos, cada um com teste que falha sem a correção: token do servidor novo enviado ao anterior ao fechar o vídeo; sessão do motor aberta quando a tela desistia entre a resposta e a entrega; resposta maior que 64 KiB aceita pelo começo; renovação do link que só acontecia uma vez por fonte.
- 2026-12-29, segunda revisão do Android. O token de um servidor também podia chegar a outro pelo relato de reprodução, pelo catálogo publicado e por uma leitura feita no meio da gravação; e a recusa atrasada de um token já trocado parava os favoritos. Corrigidos com regressões.
