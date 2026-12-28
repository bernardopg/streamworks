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
last_updated: 2026-12-28
---
## Descrição

Al Jazeera aparece como brasileira e TV Senado aparece sem país. (Achado 21.)

## Passos de implementação

- [x] Achar a regra que deu o país errado e a que faltou. — país herdado da lista e `qa` sem rótulo; nenhuma regra para a TV Senado.
- [x] Corrigir na referência de emissoras, não com exceção solta no código. — `config/channel_countries.txt`; as emissoras brasileiras com homônima ficam no classificador, como último recurso.
- [ ] Conferir na lista publicada quantos canais mudam de país e revisar a amostra.

## Critérios de aceite

- [x] Teste de regressão dos dois casos. — `tests/test_broadcaster_countries.py`.
- [ ] Contagem por país antes e depois registrada aqui, sem nome de fonte.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
