---
id: COV-01
title: "Baseline e inventário de lacunas por componente"
status: Done
assignee: bernardopg
parent: COV-00
priority: High
milestone: M1
sprint: S01
tags: [coverage, testing, baseline]
related_tasks: [COV-02, COV-03]
last_updated: 2026-12-10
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
- [x] Conferir o baseline contra o primeiro run do workflow `Coverage` no `main` e registrar diferenças de ambiente (Python 3.11 do runner x 3.14 local):
      run 47283697286 em `2bedb1a`, seção "Conferência com o primeiro run do CI" do [INVENTORY.md](INVENTORY.md).
- [x] Listar o que nenhuma ferramenta mede (shell, `androidTest/`, Playwright, fuzz) com a tarefa que vai cobrir cada item:
      `git ls-files` cruzado com o `files.json` de `4fd0aa1`; o site ficou sem dona e ganhou a [COV-18](COV-18-site-coverage.md).

## Critérios de aceite

- [x] Baseline com SHA, ambiente, comandos e contagens cobertas/instrumentadas por componente e por arquivo:
      [INVENTORY.md](INVENTORY.md) (SHA, ambiente, comandos, componentes) e
      [baseline-2bedb1a.tsv](baseline-2bedb1a.tsv) (182 arquivos; as somas por componente batem com o `summary.json` do run).
- [x] O primeiro run do `Coverage` no `main` reproduz os números do baseline (diferença explicada quando houver):
      Control Room, Hub, Electron, Android e dashboard idênticos; `tools` +603/+641 de código novo entre os commits;
      `pipeline` −3 linhas que dependem da máquina (`ffmpeg` em `/proc` e `_USE_JOURNAL`), registradas para a COV-04.
- [x] Todo código de produção fora de medição listado em [INVENTORY.md](INVENTORY.md) com a tarefa dona
      (COV-02, COV-06, COV-10 a COV-15 e COV-18), e o que fica fora por regra (entrada, tipos, configuração de build) com o motivo.

## Notas

- O `status: Done` entra no `main` com o merge do PR #83, que exige o
  `CI ok` verde.
