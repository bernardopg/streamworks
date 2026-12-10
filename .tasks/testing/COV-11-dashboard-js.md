---
id: COV-11
title: "Relatório estático: instrumentar app.js e chegar a 80%"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Low
milestone: M2
sprint: S08
tags: [coverage, testing, dashboard]
related_tasks: [COV-12]
last_updated: 2026-12-09
---
## Descrição

`src/reporting/dashboard/app.js` (cerca de 1.186 linhas) é o relatório HTML
gerado pelo pipeline. Só o `dashboard.spec.ts` do Playwright o exercita, sem
coleta de cobertura, então o componente aparece como 0% estimado.

Meta: 80% das linhas medidas.

## Passos de implementação

- [ ] Escolher a coleta: V8 coverage do Playwright (`page.coverage`) no `dashboard.spec.ts`, ou Vitest com jsdom carregando o `app.js`.
- [ ] Gerar LCOV com caminhos relativos à raiz e adicioná-lo ao workflow `Coverage` (componente `dashboard`, coletor novo).
- [ ] Cobrir filtros, ordenação, gráficos e estados vazios com dados sintéticos do pipeline.
- [ ] Criar o piso do componente em `floors.json`.
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [ ] O componente `dashboard` deixa de ser estimado e mede pelo menos 80% das linhas.
- [ ] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR).
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.
