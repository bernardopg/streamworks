---
id: ATV-24
title: "Inspeção visual da candidata à 1.28.0 na TV"
status: Done
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S15
tags: [android, tv, qa]
related_tasks: [OPS-07, UX-01]
last_updated: 2026-12-28
---
## Descrição

Repetir a inspeção de 2026-12-27 com a candidata e cobrir o que ficou de fora: favoritar, relatar fonte ruim e instalar ou remover addon.

## Passos de implementação

- [x] Percorrer as 12 telas da inspeção no aplicativo de teste, com servidor local e cópia dos dados. — 2026-12-28, candidata 1.28.0.
- [x] Cobrir favoritar, relatar fonte ruim, instalar e remover addon contra o servidor local. — os quatro feitos na caixa.
- [x] Conferir cada achado corrigido nesta release. — caixa; no Moto G7, as seis telas principais.

## Critérios de aceite

- [x] Relatório local com uma captura por achado e o resultado de cada um. — capturas locais, fora do Git.
- [x] Nenhum defeito novo de playback ou de foco sem tarefa. — os achados foram corrigidos nesta release; ver Notas.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #312, 2026-12-28.

## Notas

Achados da conferência de 2026-12-28, todos corrigidos antes da 1.28.0:

- a linha "Destaques / A–Z" cortava o título do cartão em foco no Cinema;
- o foco caía na seta de voltar depois de "Tentar de novo" num addon;
- o resultado em foco na busca ficava sob o campo;
- fontes de addon com o mesmo nome não se distinguiam;
- na tela "Não foi possível reproduzir", as teclas de canal não respondiam: só
  fechando o player dava para sair do canal fora do ar.
