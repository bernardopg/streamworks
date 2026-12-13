---
id: ATV-16
title: "Defeitos da tela inicial na TV vistos na caixa em 2026-12-13"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S02
tags: [android, tv, ui, bug]
related_tasks: [ATV-05, UX-03, CAT-08]
last_updated: 2026-12-13
---
## Descrição

Capturas da caixa em 2026-12-13 (release 1.24.0), em
[android-benchmarks.md](../../docs/platforms/android-benchmarks.md):

- "Continue assistindo" mostra três edições do mesmo canal como cards
  separados ("ESPN [FHD]", "ESPN (1080p)", "ESPN CO"), com o título cru da
  fonte em vez do nome do card.
- O cabeçalho mostra "47255 canais · 61 fontes · 14h": dado de operação na
  tela do sofá.
- Card sem logo vira uma placa magenta com iniciais ("E", "EC", "DC"), que
  domina a fileira.
- O card anuncia "4 fontes" e a ficha lista uma qualidade só ("SD").

São correções pequenas na tela atual. O redesenho (trilho lateral, fileiras
com EPG) continua na [ATV-05](ATV-05-tv-home.md) e a arte gerada na
[UX-03](UX-03-generated-channel-art.md).

## Passos de implementação

- [ ] "Continue assistindo": resolver o item do histórico para o card do catálogo e mostrar um card por canal, com o nome do card; a fonte usada por último vira a primeira tentativa ao tocar.
- [ ] Cabeçalho na TV: só marca e ações; contagem e idade do catálogo vão para Configurações (no celular, decidir junto com a UX-05).
- [ ] Placa sem logo: fundo neutro do tema e iniciais discretas até a UX-03.
- [ ] Ficha: listar as fontes do card (edição, qualidade, saúde) quando houver mais de uma, operáveis pelo D-pad; o contador do card e a ficha usam a mesma conta.
- [ ] Testes unitários do agrupamento do histórico e instrumentado da ficha com duas fontes.

## Critérios de aceite

- [ ] Capturas antes/depois na caixa das quatro situações.
- [ ] Histórico com três edições do mesmo canal mostra um card.
- [ ] Celular sem regressão (snapshots ou capturas).
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.
