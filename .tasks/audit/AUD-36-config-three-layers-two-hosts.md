---
id: AUD-36
title: "Configuração em três camadas e duas máquinas"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, ops, fase-3]
related_tasks: [CFG-02, AUD-40]
last_updated: 2026-12-27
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

- [x] UI do host envia ajuste como item da fila durável (`data/config-changes/pending/`).
- [x] Runner aplica no config do cálculo e publica de volta (`src/config_sync.py`, chamado pelo `publish_to_host.sh`).
- [x] Documentar a precedência única em `docs/operations/docker-local.md`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: ajuste enviado pela UI sintética aparece no próximo job e sobrevive à publicação (`tests/test_config_sync.py`).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Ajustes da UI perdidos | 100% (por construção) | 0 | teste ponta a ponta |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-27: o alcance era maior que o da auditoria. Desde a CFG-04 e a
  CFG-05 o Hub edita também fontes, filtros, hosts, EPGs, aliases e seeds, e
  toda essa edição no host era apagada na publicação seguinte. As três formas
  de gravação (item, ajuste e arquivo inteiro) passam agora pelo mesmo caminho.

- 2026-12-27, em produção no `1854fe58` (#270): o batimento das 07:02 passou pela
  fila nova, com `config-sync` ligado, nenhuma alteração pendente e nenhuma
  recusada. O teste ponta a ponta perde 0 ajustes; antes perdia todos.

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
