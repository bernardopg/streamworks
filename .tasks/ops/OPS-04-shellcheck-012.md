---
id: OPS-04
title: "ShellCheck 0.12 no CI (SC2337)"
status: Done
assignee: bernardopg
parent: OPS-00
priority: Low
milestone: M10
sprint: S09
tags: [ops, ci, shell]
last_updated: 2026-12-10
---
## Descrição

O ShellCheck 0.12 aponta SC2337 (código de saída de `grep -q` em pipe com
`pipefail`) em `tools/ci/android_emulator_boot.sh` e `tools/ci/watchdog.sh`.
O CI ainda usa a 0.11, que não acusa; quando a imagem do CI subir, o gate
reprova.

## Passos de implementação

- [x] Trocar os pipes com `grep -q` por `< <(cmd)` ou `<<<`.
- [x] Subir a imagem do ShellCheck do CI para 0.12 por digest (junto com Trivy
      0.77.0, archlinux, codeql-action v4.39.6 e setup-node v7.2.0).

## Critérios de aceite

- [x] `shellcheck tools/ci/*.sh tools/docker/*.sh tools/*.sh` limpo na 0.12
      (imagem pinada do CI, exit 0 em 2026-12-09).
- [x] Merge no `main` com o `CI ok` verde: PR #82 (`b8bcfaf`, 2026-12-10),
      e o `CI ok` seguiu verde no `main` até `ede80f1`.

## Notas

- 2026-12-10: a mudança entrou no PR #82 junto com o índice de canais; a
  tarefa ficou aberta só à espera do merge.
