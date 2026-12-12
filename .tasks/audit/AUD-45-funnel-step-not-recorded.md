---
id: AUD-45
title: "Passo funnel do pós-publicação não é gravado no run-state"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, médio, ops]
related_tasks: [AUD-19, OPS-02]
last_updated: 2026-12-12
---
## Descrição

**Nível: Médio.** O AUD-19 incluiu o passo `funnel` em `tools/ci/post_publish.sh`, mas `POST_PUBLISH_STEPS` de `tools/ci/run_state.py` não o lista. O funil é gerado e o registro falha a cada run.

### Evidência

Log do daily `d58fad7c` de 2026-12-11 [M]:

```
run_state.py post-publish: error: argument --step: invalid choice: 'funnel' (choose from 'channel-index', 'classification-audit', 'country-playlist', 'index-check')
post-publish: não foi possível gravar funnel no run-state
```

### Impacto

O Hub e o host não sabem se o funil do run saiu, e uma falha dele nunca vira aviso (OPS-02).

### Abordagem correta

`funnel` entra em `POST_PUBLISH_STEPS` e no rótulo do Hub. Um teste confere que todo passo chamado pelo `post_publish.sh` está no conjunto, para o próximo passo novo não repetir o erro.

## Passos de implementação

- [x] `funnel` em `POST_PUBLISH_STEPS` (`tools/ci/run_state.py`, com comentário apontando o `post_publish.sh`).
- [x] Rótulo "Funil do run" em `OperationsOverview.tsx` (`DERIVATIVE_LABELS`; `classification-audit` também ganhou rótulo, "Auditoria da classificação", pelo mesmo motivo).
- [x] `docs/operations/docker-local.md` lista o passo e os cinco nomes gravados no run-state.

## Critérios de aceite

### Testes

- [x] Teste: cada `step <nome>` de `post_publish.sh` é aceito por `run_state.py post-publish` (falha sem a correção). `test_every_step_of_the_script_is_accepted_by_run_state` em `tests/test_post_publish.py`; sem `funnel` no conjunto falha no `set(steps) <= POST_PUBLISH_STEPS`.
- [x] Teste do Hub com o passo `funnel`. `OperationsOverview.test.tsx` ("mostra versões alinhadas sem avisos") procura "Funil do run"; sem o rótulo falha com `Unable to find an element with the text: Funil do run`.

### Verificação em produção

- [x] O daily seguinte ao deploy grava `funnel` no run-state, sem a linha `invalid choice` no log. Daily `5dccabcf` de 2026-12-12 (imagem `ea1df62`): `post_publish.steps.funnel` com `status: ok` (1 s), `post_publish.status: ok`, nenhum `invalid choice` no `pipeline-2026-12-12.log`.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Lista no PR #140: `ruff check`, `ruff format --check`, `mypy src`, ShellCheck 0.12.0, `tasks_check`, `check_agent_instructions`, `check_release_metadata`, pytest 3.11 com cobertura (3.666 passed, TOTAL 99%), Hub `lint`/`typecheck`/`test:coverage` (652 passed)/`build`, Playwright (30 passed), site `npm test`/`build` e gitleaks sem vazamento.
- [x] Merge no `main` com o `CI ok` verde. PR #140, merge `ea1df62` em 2026-12-12; `CI ok` verde no PR e no `main`.

## Notas

- Achado na revisão dos runs de 2026-12-11.
