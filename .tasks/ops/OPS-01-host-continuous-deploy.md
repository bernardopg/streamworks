---
id: OPS-01
title: "Implantação contínua do host de publicação (Control Room e Hub)"
status: Done
assignee: bernardopg
parent: OPS-00
priority: High
milestone: M9
sprint: S01
tags: [ops, deploy, control-room, hub]
related_tasks: [CAT-01, OPS-03]
last_updated: 2026-12-10
---
## Descrição

O host de publicação roda o Control Room de uma imagem construída lá e serve o
renderer do Hub montado do checkout dele (`apps/hub/out/renderer`). Nada disso
acompanha o `main`: a classificação nova, o índice e as correções do Hub só
valem lá depois de atualização manual. O host é fraco (2 núcleos), então o
build do Hub deve sair da máquina de cálculo.

## Passos de implementação

- [x] `tools/ci/deploy_host.sh`: ~~com o checkout de cálculo no `main` limpo~~
      a partir do `origin/main` exportado (`tools/ci/export_main.sh`), monta e
      envia o renderer do Hub e atualiza o código do host para a mesma
      revisão. A fonte deixou de ser o checkout: os timers rodam os scripts
      dele, e com ele num branch de trabalho nada andava.
- [x] Reconstruir e reiniciar o `control-room` do host só quando a revisão
      muda, com o healthcheck como portão (`tools/ci/deploy_host_remote.sh`):
      build quebrado não toca no contêiner; contêiner sem saúde volta imagem,
      renderer e checkout. O host não roda mais o pipeline (desde
      2026-12-05), então não há run do host a esperar.
- [x] Revisão gravada na imagem do host (`STREAMWORKS_REVISION`), como na
      imagem de cálculo.
- [x] `publish_to_host.sh` chama a implantação quando a revisão do host está
      atrás (passo 7, a cada publicação). Revisão que falhou espera
      `STREAMWORKS_HOST_DEPLOY_RETRY_SECONDS` antes de nova tentativa.
- [x] Documentar em `docs/operations/docker-local.md`.
- [x] A imagem de cálculo também sai do `origin/main` exportado, e o
      `Dockerfile` instala as dependências antes do código (rebuild só de
      código de 87 s para 21 s, medido com a imagem de teste em 2026-12-10).
- [x] Testes em `tests/test_deploy_host.py`, com `docker`, `ssh` e `rsync`
      falsos e repositórios git locais: implantação completa, build quebrado,
      contêiner sem saúde, checkout divergente, build do Hub quebrado, espera
      entre tentativas e exportação que ignora trabalho em andamento.

- [x] Derivados do `post_publish.sh` (playlist por país, relatórios da raiz
      como `classification-audit.json`) vão ao host em toda publicação. Em
      2026-12-10 o publish das 04:05 viu o snapshot novo antes do
      post-publish terminar (04:10), e a `brasil-completa.m3u` nova ficou só na
      máquina de cálculo; teste
      `test_publish_ships_post_publish_derivatives_of_an_already_published_run`.

## Critérios de aceite

- [x] Um merge no `main` aparece no host em até um ciclo de publicação, sem
      comando manual. Em 2026-12-10, sem nenhum comando: `7c81584` (merge às
      01:45, saudável às 01:48), `8f14466` (02:10–02:11), `2f6530b`
      (02:25–02:28) e `7085184` (02:45–02:46), registrados em
      `data/run-state/host-deploy.json` e no journal do
      `streamworks-job@publish`.
- [x] Falha de build no host deixa a versão anterior servindo. Coberto por
      `tests/test_deploy_host.py` (build quebrado, contêiner sem saúde e
      build do Hub quebrado voltam imagem, renderer e checkout); nenhum build
      falhou em produção até o fechamento.
