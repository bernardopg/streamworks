---
id: OPS-03
title: "Versões visíveis: código, imagem, índice e run no Control Room"
status: Done
assignee: bernardopg
parent: OPS-00
priority: Medium
milestone: M10
sprint: S01
tags: [ops, control-room, observability]
related_tasks: [OPS-01]
last_updated: 2026-12-09
---
## Descrição

Não há um lugar que diga qual código está rodando em cada máquina, de qual
run é o índice servido e se a imagem de cálculo está atrás do `main`.

## Passos de implementação

- [x] `/api/state` com a revisão do código, a revisão da imagem e o `run_id`
      do índice ativo: bloco `versions` (também em
      `/api/operations/overview`) com `code_revision` (`STREAMWORKS_REVISION`
      no ambiente da imagem, ou o `.git`), `compute` (checkout, branch,
      alterações locais e revisão da imagem gravados por `laptop_job.sh`),
      `index`, `published_run_id`, `derivatives` e `warnings`.
- [x] Página de Operações do Hub mostrando essas versões e um aviso quando
      divergem: card "Versões" com badge "alinhado" ou "N divergências" e um
      aviso por divergência (host × cálculo, imagem × checkout, checkout fora
      do `main`, índice ausente ou de outro run, derivados que falharam).
- [x] Teste de contrato da rota:
      `test_state_and_operations_routes_expose_versions` e
      `test_versions_payload_reads_index_meta_status_and_pointer` em
      `tests/test_ops_versions.py`; Hub em `OperationsOverview.test.tsx`.

## Critérios de aceite

- [x] Operações mostra a revisão do host e do cálculo e o `run_id` do índice
      (testes do card no Hub: 542 passed; lint, typecheck e build com exit 0
      em 2026-12-09).

## Notas

- O host só mostra a própria revisão se a imagem for construída com
  `STREAMWORKS_REVISION` (`docs/operations/docker-local.md`); sem ela o card
  avisa. Automatizar isso no host é a OPS-01.
- O `status: Done` entra no `main` com o merge do PR #82, que exige o
  `CI ok` verde.
