---
id: COV-21
title: "Suíte Python em paralelo e ciclo de teste curto"
status: Done
assignee: bernardopg
parent: COV-00
priority: High
milestone: M3
sprint: S15
tags: [testing, ci, desempenho]
related_tasks: [COV-02]
last_updated: 2026-12-29
---
## Descrição

A suíte completa leva mais de 6 minutos num núcleo só, e o ciclo local repete o que o CI já faz. Isso atrasa toda entrega.

## Passos de implementação

- [x] Rodar a suíte com `pytest-xdist` no CI e localmente. Isolar o teste que depender de estado global ou de porta fixa. — `-n auto --dist worksteal` no CI, no pre-commit e no `preflight.sh`.
- [x] Manter `-W error`, a cobertura com branch e o piso de 93%. — os três seguem no job `pytest`.
- [x] Escrever no `AGENTS.md` o ciclo curto: teste focado na máquina e suíte completa no CI do PR. — "Ciclo recomendado".

## Critérios de aceite

- [x] Mesmo número de testes e mesma cobertura do modo serial, em 5 execuções seguidas sem falha. — `9abf4b4`: 6210 aprovados e 3 pulados nas seis execuções, nenhuma diferença por arquivo (Notas).
- [x] Tempo antes e depois registrado aqui; alvo de 2 minutos em 8 núcleos. — 104 a 115 s em 4 núcleos; em 8 núcleos não foi medido (Notas).
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #340.

## Notas

### Medição de 2026-12-29

VM Linux com 4 núcleos (Xeon a 2,10 GHz) e 16 GB, Python 3.11.18, usuário comum
e ambiente sem proxy. Comando do gate do `AGENTS.md`, com relatório JSON e
JUnit; o modo serial é o mesmo comando sem `-n auto --dist worksteal`. Todas as
execuções saíram com exit code 0.

| Modo | Antes (`dbe14a6`) | Depois (`9abf4b4`) |
| --- | --- | --- |
| Serial | 462,5 s | 312,5 s |
| Paralelo, 4 processos | 142,7 e 151,3 s | 104,2, 110,3, 114,7, 114,6 e 113,2 s |
| Testes | 6202 aprovados, 3 pulados | 6210 aprovados, 3 pulados |
| Cobertura de `src/` sem execução | 11 linhas, 13 ramos | 11 linhas, 13 ramos |

- Os dois seriais rodaram ao mesmo tempo, cada um com um processo.
- Linhas e ramos executados e ausentes foram comparados arquivo a arquivo, e os
  casos do JUnit por nome e estado. Nenhuma diferença entre o serial e as 5
  paralelas, nem na cobertura entre antes e depois.
- Os 8 testes a mais vêm da parametrização de
  `test_every_ui_operation_is_a_real_cli_command`.
- Nenhum teste intermitente apareceu. Em `b9527c3`, a suíte sem cobertura também
  passou 3 vezes com 12 processos nos 4 núcleos, uma delas em ordem inversa.
- O maior custo era o `shutdown()` dos servidores HTTP de teste: 249 testes
  parados cerca de 0,5 s cada. As outras esperas trocadas estão no commit.
- Dez mutações nos trechos que os testes alterados protegem foram reprovadas.
- Defeito de teste achado: arquivamento de fontes, em [BUGS.md](BUGS.md).

Continuam lentos por CPU, disco ou processo externo: a lista de 32 mil entradas
(12,5 s), o índice em escala de produção (12,0 s) e a publicação de ponta a
ponta (8,3 s). Os prazos de 1 s do `flock` e do cliente HTTP ficaram reais.
