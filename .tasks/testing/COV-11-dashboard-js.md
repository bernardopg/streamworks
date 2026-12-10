---
id: COV-11
title: "Relatório estático: instrumentar app.js e chegar a 80%"
status: Done
assignee: bernardopg
parent: COV-00
priority: Low
milestone: M2
sprint: S08
tags: [coverage, testing, dashboard]
related_tasks: [COV-12]
last_updated: 2026-12-10
---
## Descrição

`src/reporting/dashboard/app.js` (cerca de 1.186 linhas) é o relatório HTML
gerado pelo pipeline. Só o `dashboard.spec.ts` do Playwright o exercita, sem
coleta de cobertura, então o componente aparece como 0% estimado.

Meta: 80% das linhas medidas.

## Passos de implementação

- [x] Escolher a coleta: V8 coverage do Playwright (`page.coverage`) no `dashboard.spec.ts`, ou Vitest com jsdom carregando o `app.js`:
      V8 do Chromium, com `DASHBOARD_COVERAGE_DIR`; o `app.js` roda no
      navegador real, com HLS.js e Chart.js dublados.
- [x] Gerar LCOV com caminhos relativos à raiz e adicioná-lo ao workflow `Coverage` (componente `dashboard`, coletor novo):
      `tools/coverage/v8_to_lcov.py`, `coverage_dashboard.sh` e o job
      "Relatório estático (Chromium)".
- [x] Cobrir filtros, ordenação, gráficos e estados vazios com dados sintéticos do pipeline:
      os 9 testes existentes já davam 84,1%; dois novos cobrem mpv, Kodi,
      cópia de link e o run sem dados em todas as seções.
- [x] Criar o piso do componente em `floors.json`: 90,4% (0,5 abaixo dos
      90,89% do run 48595617501), e o dashboard entra na regra das linhas
      alteradas.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz:
      nenhum defeito achado; os testes novos passaram no código atual.

## Critérios de aceite

- [x] O componente `dashboard` deixa de ser estimado e mede pelo menos 80% das linhas:
      90,89% (1.078/1.186) no CI.
- [x] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR):
      1.186 linhas antes e depois, porque o conversor usa as mesmas linhas
      executáveis estimadas.
- [x] Cada defeito achado tem teste de regressão que falha sem a correção
      (nenhum defeito achado).

## Notas

- 2026-12-10: puxada do S08 para o S01. Branches não são medidos: o V8 dá
  intervalos de bloco, e o conversor só traduz linhas.
