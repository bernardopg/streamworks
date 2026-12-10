---
id: HUB-03
title: "Player ao vivo do Hub parado em "Validando origem""
status: Done
assignee: bernardopg
parent: HUB-00
priority: High
milestone: M7
sprint: S01
tags: [hub, player, bug]
related_tasks: [SITE-01]
last_updated: 2026-12-10
---
## Descrição

Durante as capturas do site (SITE-01), o player ao vivo do Hub desktop ficou
parado em "Validando origem", embora a sonda IPC respondesse. Pode ser
regressão do fluxo de validação de origem; precisa de reprodução e teste.

## Passos de implementação

- [x] Reproduzir com backend local e canal sintético; registrar em `testing/BUGS.md`:
      backend do projeto numa cópia descartável, playlist sintética e origem
      Xtream local (MPEG-TS gerado pelo ffmpeg; `.m3u8` que manda os headers
      e para), Hub no Electron real sob `xvfb`. O sintoma de SITE-01 **não
      reproduziu**: a IPC responde em 3,0 s e o canal toca em 4 s. O que os
      testes reproduzem é a classe do defeito (sonda sem prazo prende o
      player); registro em `testing/BUGS.md`.
- [x] Teste que falha antes da correção (Vitest ou E2E Electron): três testes
      Vitest, no renderer (`streamProbe.test.ts`), no main
      (`liveRelay.test.ts`) e no player (`VideoPlayer.test.tsx`), que ficam
      presos sem a correção.
- [x] Corrigir preservando os fallbacks de `docs/architecture/playback.md`:
      prazo de 15 s na sonda do renderer (falha vencida não fica no cache) e
      de 4 s na negociação de HLS; vencido o prazo, o fluxo segue o mesmo de
      uma sonda que falhou (próxima fonte, depois o erro).

## Critérios de aceite

- [x] Ao vivo toca no Hub desktop; teste de regressão verde: Electron real
      com a correção tocou o canal sintético em 4,0 s ("Ao vivo · 360p",
      `currentTime` 7,3 s); os três testes de regressão passam.

## Notas

- O sintoma original não reproduziu (ver `testing/BUGS.md`). Se voltar com a
  sonda respondendo, abrir tarefa nova com o log do renderer.
- O `status: Done` entra no `main` com o merge do PR que a fecha, com o
  `CI ok` verde.
