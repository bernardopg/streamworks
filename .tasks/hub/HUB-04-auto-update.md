---
id: HUB-04
title: "Atualização automática do Hub desktop (electron-updater)"
status: To Do
assignee: bernardopg
parent: HUB-00
priority: Low
milestone: M7
sprint: S11
tags: [hub, electron, distribution]
related_tasks: [HUB-05]
last_updated: 2026-12-09
---
## Descrição

O AppImage suporta atualização automática pelo `electron-updater`. O feed deve
sair dos artefatos de release do GitHub.

## Passos de implementação

- [ ] Feed a partir das releases do GitHub, com assinatura conferida.
- [ ] UI de "atualização disponível" sem baixar sozinho em rede medida.

## Critérios de aceite

- [ ] Atualização de uma versão de teste para outra num AppImage local.
