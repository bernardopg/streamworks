---
id: COV-18
title: "Site público: cobertura do Vitest e do conferidor do build"
status: Done
assignee: bernardopg
parent: COV-00
priority: Low
milestone: M2
sprint: S08
tags: [coverage, testing, site]
related_tasks: [COV-01, SITE-01]
last_updated: 2026-12-27
---
## Descrição

O site em Astro (`site/src/`, 23 arquivos, e `site/scripts/check-dist.ts`)
tem 24 testes no Vitest e roda no job `Site público` do CI, mas nenhum
coletor de `tools/coverage/` o mede: ele não aparece em `COVERAGE.md` nem no
relatório do Pages. O inventário da COV-01 (2026-12-10) achou esse código sem
tarefa dona.

## Passos de implementação

- [x] Componente `site` em `tools/coverage/coverage_report.py` (`.ts`,
      `.astro` estimado enquanto o Vitest não instrumentar Astro): a estimativa
      do `.astro` conta só o frontmatter e o `<script>` inline.
- [x] Coletor `tools/coverage/coverage_site.sh` com o provider v8 do Vitest
      e LCOV em `coverage/site-src/` (`@vitest/coverage-v8` no `site/`).
- [x] Job no workflow `Coverage`, piso em `floors.json` e badge: job "Site
      público (Astro)", piso 23,8% (0,5 abaixo dos 24,33% do run
      48577371046), `site` na regra das linhas alteradas e badge
      `component-site` no `COVERAGE.md`.

## Critérios de aceite

- [x] O relatório do Pages mostra o componente `site` com contagem
      cobertas/instrumentadas, e `.astro` não instrumentado aparece como
      estimado: run 48577371046 (branch da COV-18), `site` com 154/633
      linhas e 8 arquivos `.astro` estimados; o Pages publica no próximo run
      do `main`.
- [x] `site/scripts/check-dist.ts` coberto pelos testes do próprio site:
      `checkDist`/`main` exportados e `site/tests/check-dist.test.ts`
      (43 de 44 linhas, 33 de 35 branches).

## Notas

- 2026-12-10: puxada do S08 para o S01. O resto do site sem teste é o
  script do navegador (`src/scripts/site.ts`) e os componentes Astro; ficam
  para quando o site ganhar teste em DOM.
- 2026-12-27: o teste em DOM chegou. O `vitest.config.ts` usa o `getViteConfig`
  do Astro, então as páginas são renderizadas como no build, com a coleção de
  documentos de verdade, e os `.astro` passam a ser medidos em vez de
  estimados. `src/scripts/site.ts` roda no jsdom sobre esse mesmo HTML: menu,
  galeria, cópia de código, sumário, busca, tela cheia e changelog. Site de
  26,9% (190/705) para 98,1% (507/517) das linhas, 36 testes para 74. Doze
  defeitos plantados foram pegos; um deles, tirar a trava que impede o servidor
  de desenvolvimento de entregar arquivo de fora do repositório, só depois de o
  teste ganhar um arquivo real. Piso em 80%, que é a meta. Fica sem teste
  `src/content.config.ts`, que o Astro executa em outro processo.
