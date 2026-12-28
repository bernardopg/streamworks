---
id: CAT-11
title: "País certo para emissoras conhecidas"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: Medium
milestone: M9
sprint: S15
tags: [catalogo, pais]
related_tasks: [CAT-05]
last_updated: 2026-12-27
---
## Descrição

Al Jazeera aparece como brasileira e TV Senado aparece sem país. (Achado 21.)

## Passos de implementação

- [ ] Achar a regra que deu o país errado e a que faltou.
- [ ] Corrigir na referência de emissoras, não com exceção solta no código.
- [ ] Conferir na lista publicada quantos canais mudam de país e revisar a amostra.

## Critérios de aceite

- [ ] Teste de regressão dos dois casos.
- [ ] Contagem por país antes e depois registrada aqui, sem nome de fonte.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
