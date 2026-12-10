---
id: PIPE-04
title: "Cadência por tipo de run e lock global"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: Medium
milestone: M5
sprint: S08
tags: [pipeline, scheduler]
related_tasks: [PIPE-03]
last_updated: 2026-12-09
---
## Descrição

Com o VOD separado, o linear pode rodar com mais frequência e a full
exaustiva e o VOD semanalmente, sem dois jobs pesados ao mesmo tempo.

## Passos de implementação

- [ ] Cadência configurável por tipo (linear, full, VOD) no catálogo de configurações.
- [ ] Lock global entre jobs pesados, com motivo registrado quando um run é pulado.
- [ ] Mensagem no Telegram e na Control Room quando um job espera o lock.

## Critérios de aceite

- [ ] Teste de agendamento: dois jobs pesados nunca se sobrepõem; o pulado registra o motivo.
