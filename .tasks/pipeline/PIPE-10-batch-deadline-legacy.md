---
id: PIPE-10
title: "Prazo do lote vale também sem `on_live`"
status: Done
assignee: bernardopg
parent: PIPE-00
priority: Medium
milestone: M5
sprint: S15
tags: [pipeline, validacao]
related_tasks: [PIPE-05]
last_updated: 2026-12-28
---
## Descrição

Em `validate_http_urls` sem `on_live`, estourar o prazo do lote não cancela os trabalhadores. A chamada continua presa até o último responder.

## Passos de implementação

- [x] Teste que falha hoje: lote com um servidor que nunca responde e prazo curto. — `tests/test_coverage_http.py`.
- [x] Cancelar os trabalhadores no prazo e devolver o que ficou sem resposta como transitório. — `_task_cancelled` em `src/iptv_http.py`.

## Critérios de aceite

- [x] Teste de regressão passa e termina perto do prazo. — `tests/test_coverage_http.py`.
- [x] Nenhum resultado já obtido se perde. — coberto pelos mesmos testes.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #306, CI verde.
