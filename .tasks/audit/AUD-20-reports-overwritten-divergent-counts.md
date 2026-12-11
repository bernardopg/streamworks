---
id: AUD-20
title: "Relatórios sobrescritos e contagens divergentes entre estágios"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fase-0]
related_tasks: [AUD-19]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** O mesmo run tem três números de transitório e dois de "ok", e relatórios de um run apagam os de outro.

O diretório de relatórios é por data: uma full e um daily no mesmo dia se sobrescrevem. O `channel_index` conta "ok" com uma definição e o validate com outra. `latest-full.json` sai com campos nulos.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `data/reports/2026-12-09/`: fetch/merge/validation/daily.json são da full; os do daily `f8495fdb` se perderam [M].
- `channel_index` recebe 230.004 URLs, 199.597 em cards (30.407 sem card), 119.232 ok contra 136.603 publicadas [M].
- Run `2057cb55`: transitório = 21.774, 8.429 ou 2.966, conforme o relatório [M].
- `latest-full.json` com `connection.run_id` e `preset` nulos [M].

### Impacto

Relatórios perdidos e números que não fecham; benchmarks impossíveis [M].

### Abordagem correta

Um diretório por `run_id` e uma definição única de "ok" e de "transitório" num módulo compartilhado por validate, índice e relatórios.

## Passos de implementação

- [x] Em vez de mudar o layout (dezenas de leitores usam `reports/<dia>/`), o primeiro
      estágio de um daily ou de uma full move os relatórios soltos de outro run do dia para
      `reports/<dia>/runs/<run_id>/` (`_preserve_previous_run_reports`), por rename. Medido em
      2026-12-10: o `run-<id>.json` já guardava todos os estágios de cada run, compactados;
      o que se perdia eram os arquivos soltos (`ranking.csv`, `qos.json`, `predictions.json`,
      `validation.json` integral, `fetch.tsv`, `report.html`).
- [ ] Módulo único de classificação de resultado usado por validate, `channel_index` e relatórios.
- [ ] Investigar e corrigir as 30.407 URLs sem card.
- [ ] Preencher `connection.run_id` e `preset` no `latest-full.json`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] `tests/test_run_reports_preserved.py` (4 testes, falham sem a correção): os arquivos do
      run anterior vão para `runs/<id>/`; os que já levam o run no nome e os do VOD ficam;
      mesmo run, VOD e job sem tipo não movem nada; dono lido do primeiro relatório com
      `run_id`.
- [ ] Teste: validate e índice dão o mesmo número de ok para a mesma entrada sintética.
- [ ] Teste: toda URL publicada pertence a um card.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Relatórios perdidos por sobrescrita | ≥ 1 run | 0 | `data/reports/` |
| Diferença de ok entre validate e índice | 17.371 | 0 | `funnel.json` |
| URLs sem card | 30.407 | 0 | `channel_index.db` |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-10: preservação por run no branch `fix/aud-20-preserve-run-reports`. Seguem
  abertos o módulo único de "ok", as 30.407 URLs sem card e os campos nulos do
  `latest-full.json`: são correções de contagem, não de perda, e vão num PR próprio.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
