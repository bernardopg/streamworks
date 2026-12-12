---
id: AUD-48
title: "Registro do Telegram guarda só 240 caracteres por mensagem"
status: To Do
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

- [ ] `telegram_outbox.py` grava o texto completo de cada entrega em `logs/telegram-messages.jsonl` (id, event_key, horário, texto), com rotação por tamanho.
- [ ] `docs/operations/observability.md` documenta o arquivo e a rotação.

## Critérios de aceite

### Testes

- [ ] Teste: mensagem de 2 mil caracteres entregue aparece inteira no arquivo, com permissão 0600 (falha sem a correção).
- [ ] Teste: passar do limite rotaciona o arquivo sem perder a entrega.

### Verificação em produção

- [ ] Depois do deploy, a conclusão do daily está inteira em `logs/telegram-messages.jsonl`.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na revisão das mensagens do Telegram de 2026-12-11.
