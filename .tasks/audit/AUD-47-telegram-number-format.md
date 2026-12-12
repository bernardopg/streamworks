---
id: AUD-47
title: "Mensagens do Telegram com números em três formatos"
status: To Do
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

- [ ] Formatador pt-BR compartilhado pelos geradores de mensagens (`telegram_bot.py`, `run_pipeline_remote.sh`, `run_vod_remote.sh`, `check_performance.py`, `source_health_remote.sh`).
- [ ] Conclusão do daily, conclusão do VOD, andamento, fichas do Cinema, saúde das fontes e watchdog usam o formatador.
- [ ] Linha "Programas" só aparece com valor acima de zero.
- [ ] `docs/operations/observability.md` registra o padrão.

## Critérios de aceite

### Testes

- [ ] Teste: cada mensagem acima com número de quatro ou mais dígitos sai com ponto de milhar, e percentual com vírgula (falha sem a correção).
- [ ] Teste: VOD sem programas não tem a linha "Programas".
- [ ] Teste: as linhas de log que os parsers leem não mudaram.

### Verificação em produção

- [ ] As mensagens do daily e do watchdog seguintes ao deploy saem no formato pt-BR.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na revisão das mensagens do Telegram de 2026-12-11.
