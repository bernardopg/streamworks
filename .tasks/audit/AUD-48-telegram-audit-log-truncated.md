---
id: AUD-48
title: "Registro do Telegram guarda só 240 caracteres por mensagem"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Low
milestone: M13
sprint: S00
tags: [audit, baixo, ops, telegram]
related_tasks: [AUD-47]
last_updated: 2026-12-12
---
## Descrição

**Nível: Baixo.** `tools/ci/telegram_outbox.py` grava em `logs/telegram-sent.log` só os primeiros 240 caracteres de cada mensagem entregue. O texto completo não fica em lugar nenhum, então a revisão de 2026-12-11 não conseguiu ler o watchdog de 11 pontos nem o corpo das conclusões.

### Evidência

- Linhas do `telegram-sent.log` param no meio da palavra, por exemplo "12/175 fontes falh" [M].
- A outbox apaga o item depois da entrega; o ledger `.delivered.json` só guarda id e horário [M].

### Impacto

Sem o texto enviado, não dá para auditar o que o dono recebeu.

### Abordagem correta

O registro mantém a linha-resumo e passa a guardar o texto completo num arquivo próprio, com rotação por tamanho e permissão 0600.

## Passos de implementação

- [x] `telegram_outbox.py` grava o texto completo de cada entrega em `logs/telegram-messages.jsonl` (id, event_key, horário, texto), com rotação por tamanho. `record_message` (0600, vira `.1` acima de `STREAMWORKS_TELEGRAM_MESSAGES_MAX_BYTES`, padrão 5 MiB), usada também por `send` e `edit` do `telegram_bot.py`; erro de disco no registro e na linha-resumo não pula o ledger.
- [x] `docs/operations/observability.md` documenta o arquivo e a rotação; a variável entrou em `docs/reference/configuration.md`.

## Critérios de aceite

### Testes

- [x] Teste: mensagem de 2 mil caracteres entregue aparece inteira no arquivo, com permissão 0600 (falha sem a correção). `tests/test_telegram_messages_log.py::test_long_message_is_recorded_whole_with_mode_0600`; bot em `test_direct_bot_send_and_edit_keep_the_full_text`.
- [x] Teste: passar do limite rotaciona o arquivo sem perder a entrega. `test_rotation_keeps_one_old_file_and_every_delivery`; falha de escrita em `test_write_failure_never_blocks_delivery_or_ledger`.

### Verificação em produção

- [x] Depois do deploy, a conclusão do daily está inteira em `logs/telegram-messages.jsonl`. Daily `5dccabcf` de 2026-12-12: arquivo criado com modo 0600 (e o `.lock` também), 12 registros (início, 10 andamentos do bot com `edited: true` a partir do segundo, conclusão de 786 caracteres sem corte e o anexo do log por `filename`).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Lista no PR #140: `ruff check`, `ruff format --check`, `mypy src`, ShellCheck 0.12.0, `tasks_check`, `check_agent_instructions`, `check_release_metadata`, pytest 3.11 com cobertura (3.666 passed, TOTAL 99%), Hub `lint`/`typecheck`/`test:coverage` (652 passed)/`build`, Playwright (30 passed), site `npm test`/`build` e gitleaks sem vazamento.
- [x] Merge no `main` com o `CI ok` verde. PR #140, merge `ea1df62` em 2026-12-12; `CI ok` verde no PR e no `main`.

## Notas

- Achado na revisão das mensagens do Telegram de 2026-12-11.
- Revisão do branch (2026-12-12): a rotação do `telegram-messages.jsonl` não era atômica entre processos (bot send/edit e outbox): dois escritores perto do limite rotacionavam juntos e o segundo `os.replace` sobrescrevia o `.1`. Tamanho, rotação e append passaram a ficar sob `fcntl.flock` em `telegram-messages.jsonl.lock` (0600); lock que não abre ou fica ocupado além de 5 s só avisa e a escrita segue. Evidência: `tests/test_telegram_messages_log.py::test_concurrent_writes_near_the_limit_keep_every_line` (falha sem a correção: as 3 linhas antigas sumiam), `test_lock_failure_still_records_the_message` e `test_busy_lock_times_out_and_still_records`.
