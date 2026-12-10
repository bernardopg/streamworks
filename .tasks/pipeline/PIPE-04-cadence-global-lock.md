---
id: PIPE-04
title: "Cadência por tipo de run e lock global"
status: Done
assignee: bernardopg
parent: PIPE-00
priority: Medium
milestone: M5
sprint: S08
tags: [pipeline, scheduler]
related_tasks: [PIPE-03]
last_updated: 2026-12-10
---
## Descrição

Com o VOD separado, o linear pode rodar com mais frequência e a full
exaustiva e o VOD semanalmente, sem dois jobs pesados ao mesmo tempo.

## Passos de implementação

- [x] Cadência configurável por tipo (linear, full, VOD) no catálogo de configurações:
      `STREAMWORKS_CADENCE_DAILY|FULL|VOD` em `src/runtime_settings.py` (grupo
      "Agenda"), aplicados aos timers por `tools/ci/job_cadence.py` em todo
      `laptop_job.sh`.
- [x] Lock global entre jobs pesados, com motivo registrado quando um run é pulado:
      `tools/ci/heavy_lock.sh` no daily, na full e no VOD (que tinha só o lock
      dele); `reason=lock_busy` ou `lock_timeout` no run-state.
- [x] Mensagem no Telegram e na Control Room quando um job espera o lock:
      evento `waiting-lock` com o dono registrado, `lock_wait` no run-state e
      "aguardando lock" no histórico de runs do Hub.

## Critérios de aceite

- [x] Teste de agendamento: dois jobs pesados nunca se sobrepõem; o pulado registra o motivo:
      `tests/test_heavy_lock.py` roda o helper em processos bash com `flock`
      real (o segundo começa depois do fim do primeiro; ocupado sem espera ou
      com espera esgotada, sai com 75 e o dono registrado).

## Notas

- 2026-12-10: puxada do S08 para o S01. O padrão de cada cadência repete o
  `.timer` versionado (daily 04:00, full quarta 12:00, VOD domingo 12:00):
  sem ajuste, nada muda nos timers. Mais de um daily por dia ainda não foi
  exercitado em produção.
