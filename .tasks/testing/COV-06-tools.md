---
id: COV-06
title: "Ferramentas (tools/): de 73,5% para 90%"
status: Done
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M2
sprint: S06
tags: [coverage, testing, tools, python]
related_tasks: [COV-03]
last_updated: 2026-12-26
---
## Descrição

`tools/` mede 73,5% (2.942/4.003 linhas, 66,7% dos branches) e fica fora do
gate do PR (`--cov=src`). Oito arquivos não têm nenhuma linha executada, entre
eles os verificadores que o próprio CI usa (`check_agent_instructions.py`,
`check_release_metadata.py`). As maiores lacunas são o bot do Telegram e o
estado dos runs do pipeline (`tools/ci/`).

Meta: 90% das linhas instrumentadas de `tools/`.

## Passos de implementação

- [x] Cobrir os verificadores de CI sem teste: `check_agent_instructions.py`, `check_release_metadata.py`, `check_android_release_config.py`, `check_snapshot_budget.py`.
- [x] Cobrir `tools/ci/connection_context.py`, `run_state.py`, `telegram_outbox.py`, `validate_full_run.py` e `sync_config.py` com estado em diretório temporário.
- [x] Cobrir os ramos restantes de `tools/ci/telegram_bot.py` com cliente HTTP falso (sem rede).
- [x] Decidir, arquivo a arquivo, sobre scripts de uso manual (`profile_discover.py`, `openssf_answers.py`, `gen_grouping_parity_fixture.py`): teste ou remoção.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.
- [x] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição.

## Critérios de aceite

- [x] `tools/` com pelo menos 90% das linhas instrumentadas em um run completo do `Coverage` no `main`.
- [x] Nenhum verificador usado pelo CI com 0%.
- [x] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR).
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

## Notas

- 2026-12-26: medição focada em Python 3.11, de 84,4% para 92,5% das linhas (6.032 de 6.524). Piso de 79,8% para 90,0%, que é a meta. Os três utilitários manuais ficaram, com teste. Três defeitos em BUGS.md. Falta confirmar os 90% no run completo do `Coverage` no `main`.

- 2026-12-26: run completo do `Coverage` no `main` (`002c26e`): `tools/` com 92,5% (6.033 de 6.525 linhas), acima do piso de 90%.
