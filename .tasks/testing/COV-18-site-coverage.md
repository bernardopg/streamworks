---
id: COV-18
title: "Site público: cobertura do Vitest e do conferidor do build"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Low
milestone: M2
sprint: S08
tags: [coverage, testing, site]
related_tasks: [COV-01, SITE-01]
last_updated: 2026-12-10
---
## Descrição

O site em Astro (`site/src/`, 23 arquivos, e `site/scripts/check-dist.ts`)
tem 24 testes no Vitest e roda no job `Site público` do CI, mas nenhum
coletor de `tools/coverage/` o mede: ele não aparece em `COVERAGE.md` nem no
relatório do Pages. O inventário da COV-01 (2026-12-10) achou esse código sem
tarefa dona.

## Passos de implementação

- [ ] Componente `site` em `tools/coverage/coverage_report.py` (`.ts`,
      `.astro` estimado enquanto o Vitest não instrumentar Astro).
- [ ] Coletor `tools/coverage/coverage_site.sh` com o provider v8 do Vitest
      e LCOV em `coverage/site-src/`.
- [ ] Job no workflow `Coverage`, piso em `floors.json` e badge.

## Critérios de aceite

- [ ] O relatório do Pages mostra o componente `site` com contagem
      cobertas/instrumentadas, e `.astro` não instrumentado aparece como
      estimado.
- [ ] `site/scripts/check-dist.ts` coberto pelos testes do próprio site.
