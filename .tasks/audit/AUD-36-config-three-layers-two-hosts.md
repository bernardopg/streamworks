---
id: AUD-36
title: "Configuração em três camadas e duas máquinas"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, ops, fase-3]
related_tasks: [CFG-02, AUD-40]
last_updated: 2026-12-10
---
## Descrição

**Nível: Médio.** Um ajuste feito na UI nunca chega aos jobs e é apagado no próximo snapshot.

Os jobs leem `.env` < `environment:` do compose < ajustes da UI. A UI só existe no host e grava `config/runtime_settings.json` lá. O publish copia o config do laptop por cima do host, num sentido só.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `tools/ci/publish_to_host.sh:138-140` copia config laptop → host [M].
- `merge_mutable_config.py` só é usado pelo `droplet.sh` [M].
- Hoje latente: `runtime_settings.json` não existe em nenhuma máquina [M].

### Impacto

Ajuste perdido em silêncio assim que alguém usar a UI [I].

### Abordagem correta

Uma fonte de verdade: o ajuste da UI vira pedido na fila, aplicado no cálculo, e o host só lê.

## Passos de implementação

- [ ] UI do host envia ajuste como item da fila durável.
- [ ] Runner aplica no config do cálculo e publica de volta.
- [ ] Documentar a precedência única em `docs/operations/docker-local.md`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: ajuste enviado pela UI sintética aparece no próximo job e sobrevive à publicação.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Ajustes da UI perdidos | 100% (por construção) | 0 | teste ponta a ponta |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
