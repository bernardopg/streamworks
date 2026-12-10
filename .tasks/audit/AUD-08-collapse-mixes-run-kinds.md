---
id: AUD-08
title: "Colapso de host mistura runs VOD e linear"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fase-0]
related_tasks: [AUD-03, AUD-23]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** Um host estável no linear foi bloqueado por comparação com o pico de um run VOD, e o bloqueio vale para os dois.

`suggest_collapsed_hosts` compara o melhor run histórico com o atual lendo todos os `pipeline_runs`, sem separar o tipo do run. Um host com milhares de URLs no VOD e poucas no linear parece ter colapsado. A blocklist é única e o `normalize --vod` a aplica também.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_pipeline.py:2808` lê todos os runs [M].
- archive.org bloqueado em 2026-12-09 como "colapso 2652→18"; o pico de 2.652 veio do run VOD `38c9ec76` e o linear teve 18 ok estáveis [M].
- O daily de 2026-12-10 perdeu esses 18 [M]; o filtro do normalize (`:6313`) não olha o escopo [M].

### Impacto

18 canais perdidos hoje e cerca de 2,6 mil títulos no próximo VOD [I].

### Abordagem correta

Comparar só runs do mesmo tipo e manter blocklist por escopo (linear, VOD).

## Passos de implementação

- [ ] Filtrar `pipeline_runs` por `run_kind` em `suggest_collapsed_hosts` e `suggest_blocked_hosts`.
- [ ] Blocklist com escopo (`# scope: live|vod|all`) e normalize aplicando só o escopo dele.
- [ ] Remover o bloqueio indevido do archive.org e registrar o motivo.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: histórico sintético com run VOD de 2.652 ok e runs lineares estáveis de 18 não sugere colapso no linear.
- [ ] Teste: host bloqueado com escopo `live` não é filtrado no `normalize --vod`.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Hosts bloqueados por colapso entre tipos de run | 1 (archive.org) | 0 | relatório do host-block |
| Títulos VOD do archive.org | ~2,6 mil no run anterior | mantidos no VOD seguinte | `funnel.json` do VOD |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
