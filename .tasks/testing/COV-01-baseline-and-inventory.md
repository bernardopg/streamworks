---
id: COV-01
title: "Baseline e inventário de lacunas por componente"
status: In Progress
assignee: bernardopg
parent: COV-00
priority: High
milestone: M1
sprint: S01
tags: [coverage, testing, baseline]
related_tasks: [COV-02, COV-03]
last_updated: 2026-12-03
---
## Descrição

Medir todos os componentes no mesmo SHA, com os coletores oficiais, e listar
as lacunas por arquivo. O baseline é a régua de todas as outras tarefas:
sem ele, "subiu a cobertura" não é comparável.

Medido em `2a033d5` (2026-12-03): pipeline 100%, Control Room 100%,
tools 73,5%, Hub React 93,4%, Electron 24,3%, Android JVM 22,9%, dashboard 0%
estimado. Detalhe em [README.md](README.md) e [INVENTORY.md](INVENTORY.md).

## Passos de implementação

- [x] Criar os coletores `tools/coverage/coverage_python.sh`, `coverage_hub.sh` e `coverage_android.sh`.
- [x] Criar `tools/coverage/coverage_report.py`, que junta LCOV e JaCoCo por componente e conta arquivo não importado como descoberto.
- [x] Medir o `main` completo e gravar o baseline em [README.md](README.md), [INVENTORY.md](INVENTORY.md) e `COVERAGE.md`.
- [ ] Conferir o baseline contra o primeiro run do workflow `Coverage` no `main` e registrar diferenças de ambiente (Python 3.11 do runner x 3.14 local).
- [ ] Listar o que nenhuma ferramenta mede (shell, `androidTest/`, Playwright, fuzz) com a tarefa que vai cobrir cada item.

## Critérios de aceite

- [ ] Baseline com SHA, ambiente, comandos e contagens cobertas/instrumentadas por componente e por arquivo.
- [ ] O primeiro run do `Coverage` no `main` reproduz os números do baseline (diferença explicada quando houver).
- [ ] Todo código de produção fora de medição listado em [INVENTORY.md](INVENTORY.md) com a tarefa dona.
