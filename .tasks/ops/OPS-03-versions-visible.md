---
id: OPS-03
title: "Versões visíveis: código, imagem, índice e run no Control Room"
status: To Do
assignee: bernardopg
parent: OPS-00
priority: Medium
milestone: M10
sprint: S04
tags: [ops, control-room, observability]
related_tasks: [OPS-01]
last_updated: 2026-12-09
---
## Descrição

Não há um lugar que diga qual código está rodando em cada máquina, de qual
run é o índice servido e se a imagem de cálculo está atrás do `main`.

## Passos de implementação

- [ ] `/api/state` com a revisão do código, a revisão da imagem e o `run_id`
      do índice ativo.
- [ ] Página de Operações do Hub mostrando essas versões e um aviso quando
      divergem.
- [ ] Teste de contrato da rota.

## Critérios de aceite

- [ ] Operações mostra a revisão do host e do cálculo e o `run_id` do índice.
