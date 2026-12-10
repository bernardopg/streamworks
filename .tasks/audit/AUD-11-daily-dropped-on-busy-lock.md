---
id: AUD-11
title: "Daily descartado quando o lock dos jobs pesados está ocupado"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-0]
related_tasks: [PIPE-04]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** Uma full ou um VOD que passe das 04:00 custa um dia inteiro de frescor.

O daily usa espera de lock igual a 0 e termina `skipped` quando o lock está ocupado, sem reenfileirar.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `tools/ci/run_pipeline_remote.sh:108`: `STREAMWORKS_DAILY_LOCK_WAIT:-0` [M].
- Run `3194aa95` de 2026-12-04 terminou `skipped` com `lock_busy` [M].

### Impacto

+24 h de idade do catálogo a cada colisão [M].

### Abordagem correta

O daily espera o lock até um teto, ou é reenfileirado ao receber o código 75, e avisa no Telegram.

## Passos de implementação

- [ ] Espera padrão do daily maior que 0 (até o fim previsto do job que segura o lock).
- [ ] Código 75 reenfileira o daily na fila durável com aviso.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste de script: com o lock ocupado e liberado depois, o daily roda; com o teto estourado, reenfileira e avisa.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Dailies `skipped` por `lock_busy` | ≥ 1 (2026-12-04) | 0 | run-state |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
