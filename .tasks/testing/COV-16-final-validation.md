---
id: COV-16
title: "Validação final do épico de cobertura"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M3
sprint: S12
tags: [coverage, testing, audit]
related_tasks: [COV-01, COV-03]
last_updated: 2026-12-09
---
## Descrição

Auditar metas, estabilidade e evidências de todo o épico em um único run
completo do `Coverage` no `main`, e fechar o COV-00.

## Passos de implementação

- [ ] Rodar o `Coverage` completo no SHA final e comparar cada componente com a meta do [README.md](README.md).
- [ ] Rodar a suíte três vezes seguidas para achar teste instável; teste instável vira bug.
- [ ] Conferir que nenhuma exclusão nova foi criada para subir média.
- [ ] Atualizar `COVERAGE.md`, `floors.json`, [INVENTORY.md](INVENTORY.md) e o roadmap.

## Critérios de aceite

- [ ] Todas as metas atingidas no mesmo run, ou a lacuna restante citada com SHA e LCOV.
- [ ] Todas as filhas do COV-00 `Done` com evidência e merge no `main`.
- [ ] Limites de plataforma registrados: cobertura no Linux não prova macOS, Windows ou iOS.
