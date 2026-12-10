---
id: COV-03
title: "Pisos por componente e catraca de linhas alteradas"
status: Done
assignee: bernardopg
parent: COV-00
priority: High
milestone: M1
sprint: S01
tags: [coverage, ci, ratchet]
related_tasks: [COV-02]
last_updated: 2026-12-10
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
- [x] Documentar em `COVERAGE.md` e na skill quando e como subir um piso:
      seção "Quando e como mexer num piso" do `COVERAGE.md`, passo 5 da skill e `AGENTS.md`.
- [x] Avaliar trazer a catraca de linhas alteradas para o PR (job do `ci.yml` medindo só o diff) sem duplicar o tempo do `pytest`:
      job "Cobertura das linhas alteradas", que lê o LCOV gravado pelo pytest
      (`--cov-report=lcov:python.lcov`) e pelo Vitest (`lcovonly`) do mesmo run.
      Mede `src/` e o renderer; `tools/` fica no noturno, porque medir `tools/`
      no gate mudaria o denominador do `--cov-fail-under=93`.
- [x] Corrigir a base da janela noturna: era o último run verde, e um run
      reprovado deixava o `Coverage` vermelho todo dia desde 2026-12-05
      (5456/7453). Agora é o último run que chegou ao fim.
- [x] Regra das linhas alteradas por componente
      (`changed_production_lines.components`), com Android, Electron e
      dashboard fora até COV-08/09/10/11 e arquivo estimado fora da conta. Na
      janela que reprovou, a regra nova dá 3868/3957 (97,75%).

## Critérios de aceite

- [x] Um run com componente abaixo do piso deixa o workflow vermelho e diz qual componente e quanto:
      o job "Pisos de cobertura" repete cada falha da catraca
      (`tools: 69.9% < piso 70% (faltam 0.10 pontos; meta 90%)` em
      `test_ratchet_fails_below_floor_and_on_shrunk_denominator`).
- [x] Linhas de produção alteradas abaixo de 80% reprovam com a contagem `cobertas/total`:
      run 48412189641 (`linhas de produção alteradas: 73.21% < 80.0% (5456/7453)`) e
      `test_ratchet_changed_lines_use_git_diff_against_base`; a conta por componente sai em
      `test_changed_lines_count_only_eligible_and_instrumented_files`.
- [x] Nenhum piso desce sem motivo escrito no PR que o muda:
      `coverage_ratchet.py guard` no job do PR exige `lowered_reason` (20+ caracteres) para
      piso, `min_lines`, componente removido, mínimo das linhas alteradas e componente que sai
      da regra (`test_lowered_floors_need_a_written_reason`,
      `test_rule_changes_and_removed_component_need_a_reason`,
      `test_guard_compares_with_floors_at_base`); este PR passa pela guarda com o motivo da
      saída de Android e Electron.
- [x] Pisos recalibrados pelo CI (run 48465302626, `282333e`, verde de ponta a
      ponta): 0,5 ponto abaixo do medido. `tools` 77,3→79,8, `hub-ui` 92,8→93,0,
      `hub-electron` 23,8→24,6 e `android` 22,4→33,3 sobem; `pipeline` 99,5→99,1
      e `control-room` 99,5→99,0 descem com `lowered_reason`, por decisão do
      dono em 2026-12-10.

## Notas

- O `status: Done` entra no `main` com o merge do PR #83, que exige o
  `CI ok` verde.
