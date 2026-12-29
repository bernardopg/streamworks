---
id: OPS-07
title: "Publicar a 1.28.0 e atualizar os aparelhos"
status: Done
assignee: bernardopg
parent: OPS-00
priority: High
milestone: M10
sprint: S15
tags: [ops, release]
related_tasks: [ATV-24, PIPE-09, AUD-39]
last_updated: 2026-12-28
---
## Descrição

Fecha o sprint da release. Só começa quando as tarefas do S15 estiverem no `main`.

## Passos de implementação

- [x] PR de versão: manifestos, CHANGELOG, notas do Android e `.SRCINFO`.
- [x] `release.yml` mudou? Se sim, rodar o ensaio antes da tag. — Não mudou desde a 1.27.1; a cópia do addon do Kodi entrou depois da tag.
- [x] Tag assinada `v1.28.0` no commit que passou no `main`.
- [x] Conferir release, assinaturas, checksums e AUR. — Em 2026-12-28: 13 arquivos conferem com o `SHA256SUMS`; as 9 assinaturas são da chave `BAA02ADB…52D9`; `gh attestation verify` passa no AppImage, APK, `.deb` e `.pacman`.
- [x] Atualizar o servidor de publicação, o Hub, o celular e a caixa de teste.

## Critérios de aceite

- [x] `check_release_metadata.py` com a tag passa.
- [x] AUR em `1.28.0-1`. — O pacote compilado do repositório do AUR instala e `pacman -Qkk` não acusa arquivo alterado. A API de busca do AUR demora alguns minutos para mostrar a versão nova.
- [x] Aparelhos de teste abrem na 1.28.0 e tocam um canal. — Moto G7 (Android 15) e caixa MXQ (Android 7.1.2), pelo APK publicado, sem falha fatal no log.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
