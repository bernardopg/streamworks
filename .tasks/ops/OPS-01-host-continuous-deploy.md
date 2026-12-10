---
id: OPS-01
title: "Implantação contínua do host de publicação (Control Room e Hub)"
status: To Do
assignee: bernardopg
parent: OPS-00
priority: High
milestone: M9
sprint: S02
tags: [ops, deploy, control-room, hub]
related_tasks: [CAT-01, OPS-03]
last_updated: 2026-12-09
---
## Descrição

O host de publicação roda o Control Room de uma imagem construída lá e serve o
renderer do Hub montado do checkout dele (`apps/hub/out/renderer`). Nada disso
acompanha o `main`: a classificação nova, o índice e as correções do Hub só
valem lá depois de atualização manual. O host é fraco (2 núcleos), então o
build do Hub deve sair da máquina de cálculo.

## Passos de implementação

- [ ] `tools/ci/deploy_host.sh`: com o checkout de cálculo no `main` limpo,
      envia o renderer do Hub já construído e atualiza o código do host para a
      mesma revisão.
- [ ] Reconstruir e reiniciar o `control-room` do host só quando a revisão
      muda, fora de um run em andamento e com o healthcheck como portão.
- [ ] Revisão gravada na imagem do host (`STREAMWORKS_REVISION`), como na
      imagem de cálculo.
- [ ] `publish_to_host.sh` chama a implantação quando a revisão do host está
      atrás.
- [ ] Documentar em `docs/operations/docker-local.md`.

## Critérios de aceite

- [ ] Um merge no `main` aparece no host em até um ciclo de publicação, sem
      comando manual.
- [ ] Falha de build no host deixa a versão anterior servindo.
