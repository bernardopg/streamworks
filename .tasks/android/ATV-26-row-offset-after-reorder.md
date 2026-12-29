---
id: ATV-26
title: "Fileira do Ao vivo reabre deslocada quando a ordem dos canais muda"
status: Done
assignee: bernardopg
parent: ATV-00
priority: Low
milestone: M4
sprint: S15
tags: [android, tv, ui]
related_tasks: [ATV-05]
last_updated: 2026-12-28
---
## Descrição

Na TV, a fileira "Esportes a seguir" muda de ordem conforme o guia anda. Ao voltar para Ao vivo depois da mudança, a fileira aparece rolada até o fim: o primeiro cartão visível fica cortado por baixo do menu lateral e os primeiros canais ficam escondidos à esquerda.

## Passos de implementação

- [x] Reproduzir em teste: fileira no começo, a ordem dos canais muda, a fileira continua no começo. — `RowStartTest.rowAtTheStartStaysAtTheStart` falha sem a correção.
- [x] Corrigir na fileira de canais (`CategoryRail`, com `KeepRowAtStart`), sem mexer em fileira que a pessoa já rolou nem no foco.

## Critérios de aceite

- [x] Fileira que estava no começo continua no começo depois de uma mudança de ordem.
- [x] Fileira rolada pela pessoa e o cartão focado não se movem.
- [x] Conferido na caixa, só por teclas. — Em 2026-12-28, com o app aberto: às 04:38 o primeiro canal foi para o fim e a fileira passou a mostrar a ordem nova desde o primeiro cartão, igual à do servidor.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #324.

## Notas

- Visto na caixa em 2026-12-28, no build de publicação do código da 1.28.0, com catálogo de demonstração. Mover o foco para a fileira a traz de volta.
- Causa confirmada pelo teste: a lista guarda a posição pela chave do primeiro item visível. Quando esse item vai para o fim, a rolagem vai junto.
- O registro do defeito está em [BUGS.md](../testing/BUGS.md).
