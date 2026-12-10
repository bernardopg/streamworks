---
id: AUD-07
title: "Fichas TMDB não chegam ao host de publicação"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, vod, fase-0]
related_tasks: [AUD-25, AUD-09]
last_updated: 2026-12-10
---
## Descrição

**Nível: Crítico.** Todo o enriquecimento feito desde 2026-12-05 é invisível para o usuário.

A ficha dos títulos fica em `data/cache/vod_metadata.db`, fora do snapshot. `publish_to_host.sh` não copia esse arquivo, então o host serve um cache parado na data da migração do cálculo para o laptop.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `tools/ci/publish_to_host.sh` não cita `vod_metadata.db` (cabeçalho, linhas 29-31) [M].
- Host: 59 MB e 17.430 fichas de filme, de 2026-11-29. Local: 63,9 MB e 19.620 fichas, de 2026-12-07 [M].

### Impacto

2.190 fichas de filme a menos no app, e a diferença cresce a cada enrich [M].

### Abordagem correta

Publicar o cache de fichas de forma atômica logo depois do enrich, como os outros artefatos do run.

## Passos de implementação

- [ ] Copiar `vod_metadata.db` para o host com arquivo temporário e `mv` atômico, depois do enrich.
- [ ] Usar o backup online do SQLite (`.backup`) para não copiar o banco no meio de uma escrita.
- [ ] Expor a contagem de fichas e a data do cache no card "Versões" da aba Operações.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste shell (bats ou pytest com subprocess) que roda o trecho de publicação contra diretórios locais e confere que o cache chega e que a troca é atômica.
- [ ] Teste: falha no meio da cópia mantém o cache antigo no destino.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Fichas de filme no host | 17.430 (2026-11-29) | igual ao local no mesmo dia | `sqlite3 -readonly` nos dois lados |
| Atraso entre enrich e host | ∞ (nunca chega) | ≤ 10 min | mtime nos dois lados |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
