---
id: COV-20
title: "Teste de setas do SearchOverlay falha às vezes no CI"
status: In Progress
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M3
sprint: S00
tags: [testing, hub, flaky]
related_tasks: [COV-07, HUB-10]
last_updated: 2026-12-26
---
## Descrição

O teste "setas dão a volta na lista; Enter sem resultado não faz nada" (`apps/hub/src/renderer/src/components/SearchOverlay.test.tsx`, bloco "SearchOverlay - COV-07: bordas") falhou uma vez no job "Vitest + cobertura" do PR #197 e passou no rerun. Localmente passou três vezes seguidas.

O erro foi `AssertionError: expected "vi.fn()" to be called with arguments: [ …(3) ]` na linha 221: o `Enter` depois do `ArrowUp` não chamou o `onPlay` com o último resultado. O mesmo arquivo avisa `An update to SearchOverlay inside a test was not wrapped in act(...)`, o que sugere que a lista ainda estava atualizando quando as teclas chegaram.

## Passos de implementação

- [x] Reproduzir com o arquivo em repetição (`vitest --repeat`) e carga de CPU, como no runner.
- [x] Esperar o estado que o teste afirma (resultado em foco) antes de mandar as teclas, em vez de depender da ordem das atualizações.
- [x] Eliminar os avisos de `act(...)` do arquivo.

## Critérios de aceite

- [x] O teste passa 200 vezes seguidas em repetição local.
- [x] Nenhum aviso de `act(...)` no `SearchOverlay.test.tsx`.
- [ ] `npm run lint`, `typecheck`, `test:coverage` e `build` com exit code 0; merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-15: run do CI do PR #197, primeira tentativa.

Em 2026-12-20 a suíte completa também falhou uma vez em "junta catálogo e
addons". Depois do atalho e de duas setas para baixo, Enter não chamou
`onOpenAddonTitle`. A repetição passou. Cobrir os dois casos com respostas
do catálogo e dos addons em ordens diferentes. Conferir o foco e o item
selecionado antes do Enter, sem aumentar timeouts para esconder a falha.

Em 2026-12-20, o resultado ativo passou a expor `aria-current` e o listener de teclado acompanha a seleção no mesmo commit do React. Os dois testes verificam o foco e a seleção antes de Enter. Passaram as 200 execuções de cada caso (`--repeats=199`, 130,85 s), sem aviso de act. Mais dois testes alternam a ordem de resposta das fontes. A suíte completa passou sem avisos de act. A causa exata da falha intermitente do CI não foi isolada.

Em 2026-12-26, com seis processos ocupando a CPU, cada um dos dois casos
passou mais 61 vezes seguidas e o arquivo inteiro passou quatro vezes. A falha
não se repetiu depois da correção.
