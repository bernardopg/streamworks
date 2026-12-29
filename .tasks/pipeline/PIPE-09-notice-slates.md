---
id: PIPE-09
title: "Placa de aviso não passa como canal no ar"
status: Done
assignee: bernardopg
parent: PIPE-00
priority: High
milestone: M5
sprint: S15
tags: [pipeline, validacao]
related_tasks: [CAT-10]
last_updated: 2026-12-29
---
## Descrição

Canais que só mostram "OFFLINE", "Stream Not on Air" ou o encerramento da Pluto TV passavam na validação, somando cerca de 5% da lista com as playlists vazias. (Achado 20.)

## Passos de implementação

- [x] Reconhecer a placa pelo primeiro quadro-chave e a playlist terminada sem trecho (PR #297).
- [x] Contar as placas em separado na trava de publicação (PR #297).
- [x] Conferir um daily completo com a mudança no contêiner do pipeline.

## Critérios de aceite

- [x] Nenhuma recusa errada em 600 canais no ar.
- [x] Daily publicado, com as placas contadas e sem disparar a trava.
- [x] Merge no `main` com o `CI ok` verde.

- 2026-12-28, daily `06afad3f` (03:25 a 04:09, 2.578 s): 520 placas lidas duas
  vezes, 509 confirmadas e 11 que voltaram. A segunda leitura custou 187 s dos
  2.052 s da validação. A trava contou as placas à parte (limite próprio de 10%)
  e publicou: 10.274 fontes, contra 11.110. Sem as placas e as 710 fontes com
  morte confirmada, o resto cresceu 3,9%.
- 2026-12-29: a placa ainda passava quando a playlist chegava em pedaços; o preflight agora lê a playlist inteira (`_fill_playlist`; detalhes em `.tasks/testing/BUGS.md`).
