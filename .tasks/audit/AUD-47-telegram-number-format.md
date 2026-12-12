---
id: AUD-47
title: "Mensagens do Telegram com números em três formatos"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Low
milestone: M13
sprint: S00
tags: [audit, baixo, ops, telegram]
related_tasks: [AUD-44, AUD-48]
last_updated: 2026-12-12
---
## Descrição

**Nível: Baixo.** As mensagens do Telegram misturam três formatos de número: sem separador (`33647 de 230884` no daily), separador em inglês (`73,475` no VOD, `880,573` no andamento, `2,269` nas fichas) e ponto decimal (`98.24%` no watchdog). O padrão pt-BR é `73.475` e `98,2%`.

A mensagem do VOD mostra "🎙️ Programas: 0" em 9 de 10 envios.

### Evidência

`logs/telegram-sent.log` de 2026-12-10 e 2026-12-11 [M]: conclusão do daily, conclusão do VOD, andamento do run, fichas do Cinema e watchdog.

### Impacto

Leitura difícil e aparência descuidada no canal diário do dono.

### Abordagem correta

Um formatador pt-BR único para inteiros e percentuais de toda mensagem do Telegram. Logs do pipeline não mudam, porque há parsers que os leem.

## Passos de implementação

- [x] Formatador pt-BR compartilhado pelos geradores de mensagens (`telegram_bot.py`, `run_pipeline_remote.sh`, `run_vod_remote.sh`, `check_performance.py`, `source_health_remote.sh`). Evidência: `src/iptv_number_format.py` (`fmt_int`, `fmt_pct`, `fmt_decimal`, `fmt_num` e CLI para o shell); fica em `src` porque a triagem e a política de fontes também chegam ao Telegram.
- [x] Conclusão do daily, conclusão do VOD, andamento, fichas do Cinema, saúde das fontes e watchdog usam o formatador. Evidência: também full-validation, auto-block de hosts, `/status`, `/count`, `/sources`, `/report`, `/vault`, `/vodstatus`, alertas de saúde e de host do `iptv_pipeline.py`, `evidence_guard.py` e `check_sources.py`.
- [x] Linha "Programas" só aparece com valor acima de zero. Evidência: `run_vod_remote.sh`.
- [x] `docs/operations/observability.md` registra o padrão. Evidência: seção "Formato dos números".

## Critérios de aceite

### Testes

- [x] Teste: cada mensagem acima com número de quatro ou mais dígitos sai com ponto de milhar, e percentual com vírgula (falha sem a correção). Evidência: `tests/test_telegram_number_format.py` e `test_daily_notification_numbers_use_ptbr_format`; 38 testes falham com o código de produção anterior (`git stash`).
- [x] Teste: VOD sem programas não tem a linha "Programas". Evidência: `test_vod_summary_uses_ptbr_numbers_and_hides_empty_programs` e `test_vod_summary_shows_programs_when_there_are_recordings`.
- [x] Teste: as linhas de log que os parsers leem não mudaram. Evidência: `test_parsed_log_lines_keep_their_format` (`RESULTS_RE`, `VALIDATE_PROGRESS_RE`, `PREFLIGHT_PROGRESS_RE`) e as entradas de log antigas dos testes do bot.

### Verificação em produção

- [x] As mensagens do daily e do watchdog seguintes ao deploy saem no formato pt-BR. Daily `5dccabcf` de 2026-12-12 conferido: conclusão com `12.261 de 64.515`, `53.974`, `85,7%`, `96,8%`, `+10,9pp`, `77,0%`, e andamento com `7.550/12.535 (60,2%)`. Watchdog de 2026-12-12 09:04 conferido: `Streams funcionais: 53.974` e queda de host `de 1.572 para 0`.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Lista no PR #140: `ruff check`, `ruff format --check`, `mypy src`, ShellCheck 0.12.0, `tasks_check`, `check_agent_instructions`, `check_release_metadata`, pytest 3.11 com cobertura (3.666 passed, TOTAL 99%), Hub `lint`/`typecheck`/`test:coverage` (652 passed)/`build`, Playwright (30 passed), site `npm test`/`build` e gitleaks sem vazamento.
- [x] Merge no `main` com o `CI ok` verde. PR #140, merge `ea1df62` em 2026-12-12; `CI ok` verde no PR e no `main`.

## Notas

- Achado na revisão das mensagens do Telegram de 2026-12-11.
- O motivo "fix" da triagem só tem uma forma no código ("corrigir a URL ou o espelho", agora `FIX_FETCH_ACTION`); a variante "corrigir URL ou o espelho" não aparece no código, no histórico do Git nem nos logs de 2026-12, e um teste fixa a forma única.
- `run_state.py aux-health` passou a dizer "há 11 dias" (dias inteiros) em vez de "11.0 dias": o módulo é copiado sozinho para raízes de teste e não depende de `src/`.
- Revisão do branch (2026-12-12): o veredito de `tools/check_snapshot_budget.py`, que o watchdog manda ao Telegram, ainda saía cru ("62.3 MiB · 135783 canais"); agora usa `fmt_decimal`/`fmt_int` ("62,3 MiB · 135.783 canais"). Evidência: `tests/test_control_room_http_contracts.py::test_snapshot_budget_verdict_uses_ptbr_numbers` (falha sem a correção).
- Os blocos `VALIDATION_METRICS` e `HEALTH_METRICS` de `run_pipeline_remote.sh` importavam `iptv_number_format` sem fallback: sem o módulo, o import derrubava o bloco e a mensagem perdia todas as métricas. Agora caem para o número cru, como o watchdog. Evidência: `tests/test_ci_pipeline_notification.py::test_metrics_fall_back_to_raw_numbers_without_the_formatter` (cópia do orquestrador fora do repositório; falha sem a correção).
