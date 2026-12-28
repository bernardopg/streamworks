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
last_updated: 2026-12-28
---
## Descrição

Esportes abre com jogos já encerrados, sem logo. O contador do chip vai de 109 para 141 ao abrir a categoria. (Achado 19.)

## Passos de implementação

- [x] Reconhecer data e hora no nome do evento e tirar da frente, ou da lista, o que já terminou. Sem data confiável, o canal fica. — `src/sports_events.py`; o jogo sai seis horas depois do início.
- [ ] Contar no chip o mesmo conjunto que a lista mostra.

## Critérios de aceite

- [x] Testes com nomes sintéticos: passado, em andamento, futuro e sem data, inclusive virada de ano e fuso. — `test_index_hides_only_finished_events`, `test_missing_year_is_the_nearest_across_new_year`.
- [ ] Teste: contador do chip igual ao total da lista.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
