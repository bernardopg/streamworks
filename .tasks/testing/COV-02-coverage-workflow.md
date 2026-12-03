---
id: COV-02
title: "Workflow de cobertura, relatório e badges no Pages"
status: In Progress
assignee: bernardopg
parent: COV-00
priority: High
milestone: M1
sprint: S01
tags: [coverage, ci, github-actions]
related_tasks: [COV-01, COV-03]
last_updated: 2026-12-03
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
- [ ] Habilitar o GitHub Pages com origem "GitHub Actions" e criar a variável `COVERAGE_PAGES=true` no repositório.
- [ ] Rodar o workflow por `workflow_dispatch` no `main` e conferir site, badges e resumo.
- [ ] Trocar os badges estáticos do `COVERAGE.md` pelos endpoints publicados, se ainda não resolverem.

## Critérios de aceite

- [ ] Um run noturno completo no `main` publica o site e os badges, e o `COVERAGE.md` mostra os números dele.
- [ ] Coletor que falha deixa o componente "sem medição" no resumo e não publica Pages parcial.
- [ ] `yamllint`, `actionlint`, `zizmor` e `pytest tests/test_ci_workflows.py` verdes.

## Notas

Habilitar o Pages: `gh api -X POST repos/bernardopg/streamworks/pages -f build_type=workflow`
e `gh variable set COVERAGE_PAGES --body true`. Ambos mudam a configuração do
repositório público; só com autorização do dono.
