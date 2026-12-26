---
id: AUD-50
title: "Mensagens do Telegram: duração com ponto de milhar, taxa contra a mediana antiga e aspas escapadas"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Low
milestone: M13
sprint: S00
tags: [audit, baixo, ops, observabilidade]
related_tasks: [AUD-44, AUD-47]
last_updated: 2026-12-26
---
## Descrição

**Nível: Baixo.** Três sobras vistas nas mensagens de 2026-12-12, depois da AUD-44 e da AUD-47:

1. **Duração com ponto de milhar.** A conclusão do daily traz "🐢 Etapa mais lenta: logos (2.284s)". Em pt-BR isso se lê como 2,3 segundos; são 38 minutos.
2. **Taxa contra a mediana antiga.** Com `config_changed`, a linha "📉 Vs. anterior" dá lugar à linha 🧭, mas "📈 Taxa incluindo cache: 96,8% (+10,9pp vs mediana da coorte)" continua comparando com a mediana das fontes antigas.
3. **Aspas escapadas.** O watchdog mostra `Fonte em quarentena &#x27;nome&#x27; perdeu estabilidade`: o escape de HTML troca o apóstrofo por uma entidade que o Telegram não desfaz.

### Evidência

- Conclusão do daily `5dccabcf` de 2026-12-12, em `logs/telegram-messages.jsonl` [M].
- Watchdog de 2026-12-12 09h04 [M].

### Impacto

Leitura errada de um número e ruído visual; nenhuma decisão automática depende disso.

## Passos de implementação

- [x] Duração de etapa em `XhYYm`/`YmZZs` na conclusão do daily. `fmt_duration` em `src/iptv_number_format.py`, usado na linha "🐢 Etapa mais lenta" de `run_pipeline_remote.sh` (com reserva em segundos crus se o formatador faltar). Full e VOD não têm essa linha.
- [x] Com `config_changed`, a linha da taxa sai sem o delta contra a mediana. "📈 Taxa incluindo cache: 96,8%", seguida da linha 🧭.
- [x] Escape de HTML das mensagens sem trocar apóstrofo (`quote=False` onde o texto não vai em atributo). `notify_telegram.sh` e `telegram_outbox.py` (título e corpo).

## Critérios de aceite

### Testes

- [x] Teste: etapa de 2.284 s sai como "38m04s" (falha sem a correção). `test_fmt_duration` e a conclusão do daily em `test_daily_notification_numbers_use_ptbr_format` ("validate (1h27m)").
- [x] Teste: com `config_changed`, a linha da taxa não tem "vs mediana". `test_config_change_explains_the_new_baseline`.
- [x] Teste: nome de fonte entre apóstrofos chega sem `&#x27;`. `test_telegram_keeps_quotes_readable` e `test_cli_message_keeps_quotes_readable`.

### Verificação em produção

- [x] Daily e watchdog seguintes ao deploy saem com os três pontos corrigidos.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, ShellCheck 0.12.0, pytest 3.11 com cobertura (3.698 passed, TOTAL 99%), site `npm test`/`build`, `tasks_check`.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na verificação em produção do PR #140, em 2026-12-12.
- 2026-12-26: conferido em produção. Os dailies de 2026-12-25 mostram "validate (14m29s)" e "validate (17m10s)", e nenhuma mensagem do período tem `&#x27;`.
