---
id: HUB-04
title: "Atualização automática do Hub desktop"
status: In Progress
assignee: bernardopg
parent: HUB-00
priority: Low
milestone: M7
sprint: S11
tags: [hub, electron, distribution]
related_tasks: [HUB-05]
last_updated: 2026-12-26
---
## Descrição

O AppImage suporta atualização automática pelo `electron-updater`. O feed deve
sair dos artefatos de release do GitHub.

## Passos de implementação

- [x] Feed a partir das releases do GitHub, com assinatura conferida.
- [x] UI de "atualização disponível" sem baixar sozinho em rede medida.

## Critérios de aceite

- [x] Atualização de uma versão de teste para outra num AppImage local.

## Notas

- 2026-12-26: sem `electron-updater`: o hash do feed dele não confere a assinatura GPG que as releases já trazem. Prova: um AppImage deste código, marcado 1.27.0 e com perfil isolado, ofereceu a 1.27.1 publicada em 28 s, baixou e conferiu a assinatura em 5 s, trocou o arquivo (SHA-256 igual ao do manifesto) e guardou o anterior em `.previous`.
