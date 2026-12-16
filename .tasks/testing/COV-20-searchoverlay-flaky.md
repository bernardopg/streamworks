---
id: COV-20
title: "Teste de setas do SearchOverlay falha às vezes no CI"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Low
milestone: M3
sprint: S00
tags: [testing, hub, flaky]
related_tasks: [COV-07, HUB-10]
last_updated: 2026-12-15
---
## Descrição

O teste "setas dão a volta na lista; Enter sem resultado não faz nada" (`apps/hub/src/renderer/src/components/SearchOverlay.test.tsx`, bloco "SearchOverlay - COV-07: bordas") falhou uma vez no job "Vitest + cobertura" do PR #197 e passou no rerun. Localmente passou três vezes seguidas.

O erro foi `AssertionError: expected "vi.fn()" to be called with arguments: [ …(3) ]` na linha 221: o `Enter` depois do `ArrowUp` não chamou o `onPlay` com o último resultado. O mesmo arquivo avisa `An update to SearchOverlay inside a test was not wrapped in act(...)`, o que sugere que a lista ainda estava atualizando quando as teclas chegaram.

## Passos de implementação

- [ ] Reproduzir com o arquivo em repetição (`vitest --repeat`) e carga de CPU, como no runner.
- [ ] Esperar o estado que o teste afirma (resultado em foco) antes de mandar as teclas, em vez de depender da ordem das atualizações.
- [ ] Eliminar os avisos de `act(...)` do arquivo.

## Critérios de aceite

- [ ] O teste passa 200 vezes seguidas em repetição local.
- [ ] Nenhum aviso de `act(...)` no `SearchOverlay.test.tsx`.
- [ ] `npm run lint`, `typecheck`, `test:coverage` e `build` com exit code 0; merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-15: run do CI do PR #197, primeira tentativa.
