---
id: HUB-07
title: "TypeScript 7 e remedição da toolchain do Hub"
status: To Do
assignee: bernardopg
parent: HUB-00
priority: Low
milestone: M7
sprint: S12
tags: [hub, deps, toolchain]
last_updated: 2026-12-09
---
## Descrição

O TypeScript 7 (compilador nativo) está bloqueado pelo `typescript-eslint`,
que declara `typescript <6.1.0`. Destravar quando houver versão compatível e,
junto, remedir o tempo de lint/typecheck/test/build.

## Passos de implementação

- [ ] Acompanhar o `typescript-eslint`; subir o TS em PR isolado quando compatível.
- [ ] `tsc --noEmit` nos dois `tsconfig` com os mesmos diagnósticos.
- [ ] Remedir a tabela de tempos da toolchain.

## Critérios de aceite

- [ ] `npm run typecheck` verde nos dois projetos e sem regressão de tempo no CI.
