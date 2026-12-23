---
id: COV-17
title: "E2E do catálogo indexado no navegador e no Electron"
status: To Do
assignee: bernardopg
parent: COV-00
priority: High
milestone: M3
sprint: S04
tags: [testing, e2e, catalog, hub, electron]
related_tasks: [COV-12, CAT-01]
last_updated: 2026-12-23
---
## Descrição

A conferência visual de 2026-12-09 achou 13 defeitos que nenhum teste pegava
(ordem por país, contagens, logo 403, título do player). Ela foi feita à mão,
com o Electron aberto pelo `_electron` do Playwright sob `xvfb`. Isso deve
virar teste.

## Passos de implementação

- [ ] Fixture sintética de índice (sem dado real) e backend de teste.
- [ ] Playwright no navegador (desktop e viewport de celular): Esportes +
      Brasil, Saúde "Todas", +18, seletor de fontes, título do player.
- [ ] O mesmo roteiro no Electron com `_electron` e `xvfb-run`.
- [ ] Job no CI.

## Critérios de aceite

- [ ] O E2E reprova se a seção Brasil não vier primeiro, se um logo do índice
      responder 403 ou se o título do player mostrar o nome da fonte.

Em 2026-12-23, a regressão no índice SQLite confirmou que o fallback
de um card não inclui a mesma rede de outra UF. As nove variantes do
teste geram cinco cards estaduais e um nacional. A prova cobre os dados
do catálogo e não substitui o fluxo de navegação no Hub.

Em 2026-12-23, 89 testes de índice, escopo e recuperação passaram após
sincronizar a seleção esportiva dos EUA com o gênero do índice. A regressão
verifica o conjunto exato de URLs retornado para a seleção do Hub.
