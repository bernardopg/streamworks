---
id: CAT-10
title: "Esportes não mostra jogo encerrado e o contador não muda ao abrir"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: High
milestone: M9
sprint: S15
tags: [catalogo, esportes]
related_tasks: [CAT-04, PIPE-09]
last_updated: 2026-12-27
---
## Descrição

Esportes abre com jogos já encerrados, sem logo. O contador do chip vai de 109 para 141 ao abrir a categoria. (Achado 19.)

## Passos de implementação

- [ ] Reconhecer data e hora no nome do evento e tirar da frente, ou da lista, o que já terminou. Sem data confiável, o canal fica.
- [ ] Contar no chip o mesmo conjunto que a lista mostra.

## Critérios de aceite

- [ ] Testes com nomes sintéticos: passado, em andamento, futuro e sem data, inclusive virada de ano e fuso.
- [ ] Teste: contador do chip igual ao total da lista.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
