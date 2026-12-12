---
id: AUD-45
title: "Passo funnel do pós-publicação não é gravado no run-state"
status: To Do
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

- [ ] `funnel` em `POST_PUBLISH_STEPS`.
- [ ] Rótulo "Funil do run" em `OperationsOverview.tsx`.
- [ ] `docs/operations/docker-local.md` lista o passo.

## Critérios de aceite

### Testes

- [ ] Teste: cada `step <nome>` de `post_publish.sh` é aceito por `run_state.py post-publish` (falha sem a correção).
- [ ] Teste do Hub com o passo `funnel`.

### Verificação em produção

- [ ] O daily seguinte ao deploy grava `funnel` no run-state, sem a linha `invalid choice` no log.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na revisão dos runs de 2026-12-11.
