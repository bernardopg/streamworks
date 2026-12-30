---
id: OPS-00
title: "Épico: implantação contínua e operação observável"
status: In Progress
assignee: bernardopg
priority: Medium
milestone: M10
sprint: S02
tags: [epic, ops, deploy]
related_tasks: [CAT-01]
last_updated: 2026-12-29
---
## Descrição

Hoje o código só chega aos runs e ao host de publicação quando alguém lembra
de reconstruir a imagem e atualizar o host. A partir de 2026-12-09 a imagem
de cálculo se reconstrói sozinha quando o `main` anda (`laptop_job.sh`) e os
derivados do snapshot saem em todo run (`post_publish.sh`). Falta o host de
publicação, avisos quando algo falha e versões visíveis.

## Passos de implementação

- [x] [OPS-01](OPS-01-host-continuous-deploy.md): Implantação contínua do host de publicação (Control Room e Hub)
- [x] [OPS-02](OPS-02-post-publish-alerts.md): Aviso no Telegram quando os derivados do snapshot falham
- [x] [OPS-03](OPS-03-versions-visible.md): Versões visíveis: código, imagem, índice e run no Control Room
- [x] [OPS-04](OPS-04-shellcheck-012.md): ShellCheck 0.12 no CI (SC2337)
- [x] [OPS-05](OPS-05-route-latency.md): Latência do proxy de logo e das rotas do índice no log e no painel
- [ ] [OPS-06](OPS-06-codeql-kotlin-override.md): CodeQL sem override de Kotlin quando o extrator aceitar o Kotlin do app
- [x] [OPS-07](OPS-07-release-1-28-0.md): Publicar a 1.28.0 e atualizar os aparelhos
- [x] [OPS-08](OPS-08-laptop-network.md): Jobs do notebook esperam a rede e não gastam o plano do celular

## Critérios de aceite

- [ ] Todas as filhas `Done` ou descartadas com decisão registrada.
- [ ] Um merge no `main` chega aos runs e ao host sem passo manual.
