---
id: CAT-11
title: "País certo para emissoras conhecidas"
status: Done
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
- [x] Conferir na lista publicada quantos canais mudam de país e revisar a amostra.

## Critérios de aceite

- [x] Teste de regressão dos dois casos. — `tests/test_broadcaster_countries.py`.
- [x] Contagem por país antes e depois registrada aqui, sem nome de fonte.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.

- 2026-12-28, listas publicadas dos daily `aa2266cb` (antes) e `06afad3f`
  (depois). Das 9.878 fontes presentes nas duas, 52 mudaram de país. A amostra
  inteira foi lida e nenhuma ficou errada.

  | País | Antes | Depois |
  |---|---|---|
  | BR | 9.802 | 8.819 |
  | sem país | 1.179 | 1.093 |
  | US | 128 | 146 |
  | FR | 0 | 74 |
  | GB | 0 | 37 |
  | QA | 0 | 30 |
  | DE | 0 | 27 |
  | outros | 1 | 48 |

  Toda Al Jazeera está em QA e toda TV Senado em BR. A queda do BR vem das
  placas de aviso e das fontes mortas (PIPE-09), não da troca de país. Os
  países novos são, na maior parte, notícias internacionais que o recorte
  passou a aceitar.
