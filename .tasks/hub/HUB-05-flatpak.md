---
id: HUB-05
title: "Publicar o Hub em Flatpak/Flathub"
status: Done
assignee: bernardopg
parent: HUB-00
priority: Low
milestone: M7
sprint: S11
tags: [hub, electron, distribution, linux]
related_tasks: [HUB-04]
last_updated: 2026-12-30
---
## Descrição

Flatpak dá maior alcance no Linux com sandbox; o electron-builder tem alvo
`flatpak`. Avaliar também Snap.

## Passos de implementação

- [x] Manifesto Flatpak e build no CI. — `packaging/flatpak/`, `tools/build_flatpak.sh` e `.github/workflows/flatpak.yml` (PR #335).
- [x] Permissões mínimas (rede, áudio, GPU) documentadas. — [flatpak.md](../../docs/platforms/flatpak.md), com `tests/test_flatpak_packaging.py`.

## Critérios de aceite

- [x] Flatpak instala e toca um canal num ambiente limpo. — `e2e/flatpak.spec.ts` no runner do CI, verde em `e1612a49`.

## Notas

- 2026-12-30: fechada com o merge do PR #350. O envio ao Flathub não é critério desta tarefa e depende de quem mantém o projeto: o manifesto precisa ser escrito por uma pessoa e o app, compilado do código-fonte. O que falta está em [flatpak.md](../../docs/platforms/flatpak.md). Som, placa de vídeo e bandeja num computador real não foram provados.
