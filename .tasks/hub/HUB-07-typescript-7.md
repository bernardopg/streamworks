---
id: HUB-07
title: "TypeScript 7 e remedição da toolchain do Hub"
status: Done
assignee: bernardopg
parent: HUB-00
priority: Low
milestone: M7
sprint: S12
tags: [hub, deps, toolchain]
last_updated: 2026-12-14
---
## Descrição

O TypeScript 7 (compilador nativo) está bloqueado pelo `typescript-eslint`,
que declara `typescript <6.1.0`. Destravar quando houver versão compatível e,
junto, remedir o tempo de lint/typecheck/test/build.

## Passos de implementação

- [x] Acompanhar o `typescript-eslint`; subir o TS em PR isolado quando compatível.
      O `typescript-eslint` 8.76 continua sem suportar o 7.0, mas o TS 7 entrou
      sem esperar: `@typescript/native` (alias de `typescript@^7.0.2`) fornece o
      `tsc`, e `typescript` aponta para `@typescript/typescript6`, o pacote
      oficial de convivência, de onde o `typescript-eslint` lê a API do 6.0.
      Entrou no bump geral do PR #182, não num PR isolado.
- [x] `tsc --noEmit` nos dois `tsconfig` com os mesmos diagnósticos.
      TS 7.0.2 e TS 6.0.3 (`tsc6`) saem os dois sem diagnóstico nos dois
      projetos (2026-12-14).
- [x] Remedir a tabela de tempos da toolchain (ver Notas).

## Critérios de aceite

- [x] `npm run typecheck` verde nos dois projetos e sem regressão de tempo no CI.
      O passo `npm run typecheck` caiu de 7 s para 1 s no CI; PR #182 com o
      `CI ok` verde e merge no `main` em `eb7b9e2`.

## Notas

- Typecheck local dos dois `tsconfig`, três rodadas, mesma máquina
  (2026-12-14): TS 7.0.2 em 2,6 s, 5,1 s e 3,6 s; TS 6.0.3 em 29,2 s, 20,5 s
  e 26,3 s.
- CI, workflow `CI`, run de `d37d115` (antes) contra `eb7b9e2` (depois):

  | Job | Passo | Antes | Depois |
  |---|---|---|---|
  | TypeScript | `npm run typecheck` | 7 s | 1 s |
  | ESLint | `npm run lint` | 12 s | 12 s |
  | Vitest + cobertura | `npm run test:coverage` | 34 s | 43 s |
  | Hub E2E | `npm run build` | 52 s | 44 s |

  O job TypeScript inteiro foi de 19 s para 30 s: o tempo a mais está no
  setup e na instalação (o ESLint, sem mudança de passo, também foi de 25 s
  para 32 s). O Vitest subiu junto com o jsdom 31.3; uma rodada só não separa
  isso de ruído do runner.
- O site continua no TypeScript 6.0.3: o `astro check` usa a API JS, que o
  7.0 não tem.
- Próximo passo, fora desta tarefa: quando o `typescript-eslint` suportar a
  API do 7.1, tirar o alias `@typescript/typescript6` (regra `ignore` do
  `.github/dependabot.yml`).
