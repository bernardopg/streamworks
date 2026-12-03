---
id: COV-03
title: "Pisos por componente e catraca de linhas alteradas"
status: To Do
assignee: bernardopg
parent: COV-00
priority: High
milestone: M1
sprint: S01
tags: [coverage, ci, ratchet]
related_tasks: [COV-02]
last_updated: 2026-12-03
---
## Descrição

`tools/coverage/floors.json` guarda, por componente, o piso (`min_percent`,
0,5 ponto abaixo do medido), a meta final e o tamanho mínimo do denominador
(`min_lines`), para que arquivo que some do relatório não suba a média.
`tools/coverage/coverage_ratchet.py` reprova quando um componente fica abaixo
do piso e quando menos de 80% das linhas de produção alteradas desde o último
relatório estão cobertas.

O gate do PR (`--cov-fail-under=93` no `ci.yml` e os limites do
`vitest.config.ts`) continua como está; a catraca roda no workflow noturno.

## Passos de implementação

- [x] Criar `floors.json` com os números do baseline e `coverage_ratchet.py` com a regra de linhas alteradas.
- [x] Ligar o ratchet ao job `Pisos de cobertura` do workflow `Coverage`.
- [ ] Documentar em `COVERAGE.md` e na skill quando e como subir um piso.
- [ ] Avaliar trazer a catraca de linhas alteradas para o PR (job do `ci.yml` medindo só o diff) sem duplicar o tempo do `pytest`.

## Critérios de aceite

- [ ] Um run com componente abaixo do piso deixa o workflow vermelho e diz qual componente e quanto.
- [ ] Linhas de produção alteradas abaixo de 80% reprovam com a contagem `cobertas/total`.
- [ ] Nenhum piso desce sem motivo escrito no PR que o muda.
