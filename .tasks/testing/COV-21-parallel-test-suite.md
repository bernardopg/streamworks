---
id: COV-21
title: "Suíte Python em paralelo e ciclo de teste curto"
status: To Do
assignee: bernardopg
parent: COV-00
priority: High
milestone: M3
sprint: S15
tags: [testing, ci, desempenho]
related_tasks: [COV-02]
last_updated: 2026-12-27
---
## Descrição

A suíte completa leva mais de 6 minutos num núcleo só, e o ciclo local repete o que o CI já faz. Isso atrasa toda entrega.

## Passos de implementação

- [ ] Rodar a suíte com `pytest-xdist` no CI e localmente. Isolar o teste que depender de estado global ou de porta fixa.
- [ ] Manter `-W error`, a cobertura com branch e o piso de 93%.
- [ ] Escrever no `AGENTS.md` o ciclo curto: teste focado na máquina e suíte completa no CI do PR.

## Critérios de aceite

- [ ] Mesmo número de testes e mesma cobertura do modo serial, em 5 execuções seguidas sem falha.
- [ ] Tempo antes e depois registrado aqui; alvo de 2 minutos em 8 núcleos.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
