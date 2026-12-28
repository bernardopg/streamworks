---
id: OPS-07
title: "Publicar a 1.28.0 e atualizar os aparelhos"
status: To Do
assignee: bernardopg
parent: OPS-00
priority: High
milestone: M10
sprint: S15
tags: [ops, release]
related_tasks: [ATV-24, PIPE-09, AUD-39]
last_updated: 2026-12-27
---
## Descrição

Fecha o sprint da release. Só começa quando as tarefas do S15 estiverem no `main`.

## Passos de implementação

- [ ] PR de versão: manifestos, CHANGELOG, notas do Android e `.SRCINFO`.
- [ ] `release.yml` mudou? Se sim, rodar o ensaio antes da tag.
- [ ] Tag assinada `v1.28.0` no commit que passou no `main`.
- [ ] Conferir release, assinaturas, checksums e AUR.
- [ ] Atualizar o servidor de publicação, o Hub, o celular e a caixa de teste.

## Critérios de aceite

- [ ] `check_release_metadata.py` com a tag passa.
- [ ] AUR em `1.28.0-1`.
- [ ] Aparelhos de teste abrem na 1.28.0 e tocam um canal.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
