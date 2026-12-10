---
id: COV-02
title: "Workflow de cobertura, relatório e badges no Pages"
status: Done
assignee: bernardopg
parent: COV-00
priority: High
milestone: M1
sprint: S01
tags: [coverage, ci, github-actions]
related_tasks: [COV-01, COV-03]
last_updated: 2026-12-10
---
## Descrição

`.github/workflows/coverage.yml` roda toda noite (se entrou commit) e sob
demanda: um job por coletor (Python, Hub, Android), um job de relatório que
junta tudo, um de publicação no GitHub Pages e um que confere os pisos. Não
roda em PR: o gate de merge continua no `ci.yml`.

Nenhum job faz push com o `GITHUB_TOKEN` (regra de `tests/test_ci_workflows.py`),
então os badges saem do Pages (`badges/*.json` no formato endpoint do
shields.io), não de um branch de badges.

## Passos de implementação

- [x] Escrever o workflow com actions pinadas por SHA, `persist-credentials: false` e permissões mínimas por job.
- [x] Gerar `summary.md` no resumo do run, artifact `coverage-site` e `badges/*.json`.
- [x] Habilitar o GitHub Pages com origem "GitHub Actions" e criar a variável `COVERAGE_PAGES=true` no repositório:
      conferido em 2026-12-10 (`build_type: workflow`, variável criada em 2026-12-03, site respondendo 200).
- [x] Rodar o workflow por `workflow_dispatch` no `main` e conferir site, badges e resumo:
      run 48466717816 em `ce58343` (2026-12-10), todos os jobs verdes; o Pages
      serve o `summary.json` desse commit e o badge total mostra 77,4%.
- [x] Trocar os badges estáticos do `COVERAGE.md` pelos endpoints publicados, se ainda não resolverem:
      os badges já são endpoints do shields.io e resolvem (`badges/coverage.json` publicado de `4fd0aa1`).

## Critérios de aceite

- [x] Um run noturno completo no `main` publica o site e os badges, e o `COVERAGE.md` mostra os números dele:
      o agendado 47283697286 (`2bedb1a`, 2026-12-04) e o 48412189641 (`4fd0aa1`)
      publicaram o Pages; o `COVERAGE.md` mostra os números do run 48466717816
      do `main`, os mesmos do `summary.json` publicado.
- [x] Coletor que falha deixa o componente "sem medição" no resumo e não publica Pages parcial:
      `test_coverage_pages_only_publishes_a_complete_report` (o `complete` só
      vale `true` com os três coletores verdes, e o artifact e o deploy do
      Pages dependem dele) e `test_main_builds_summary_badges_and_flags_unmeasured_collectors`.
- [x] `yamllint`, `actionlint`, `zizmor` e `pytest tests/test_ci_workflows.py` verdes (2026-12-10).

## Notas

Habilitar o Pages: `gh api -X POST repos/bernardopg/streamworks/pages -f build_type=workflow`
e `gh variable set COVERAGE_PAGES --body true`. Ambos mudam a configuração do
repositório público; só com autorização do dono (dada em 2026-12-10; o
Pages já estava ativo).

O `status: Done` entra no `main` com o merge do PR que o fecha, com o
  `CI ok` verde.
