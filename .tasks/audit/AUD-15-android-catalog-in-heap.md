---
id: AUD-15
title: "Android monta o catálogo inteiro no heap"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-2]
related_tasks: [AUD-39, CAT-02, AUD-14]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** Na TV de 1 GB o app fica no limite da memória, e o fallback v1 é OOM certo.

O sync monta todos os grupos em memória e grava `catalog.json` (41 MiB) além dos chunks. O fallback v1 lê até 64 MiB em `ByteArray`, converte em `String` UTF-16 e desserializa.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- PSS de 157 MB na home da MXQ com 46 mil canais; heap de 192 MB [M].
- `PublishedCatalogClient.kt:149` (`groups.addAll`) e `:292-296` (fallback v1) [M].
- Catálogo duplicado no disco: chunks (~40 MiB) e `catalog.json` (41 MiB) [M].

### Impacto

OOM provável na MXQ no fallback v1 [I]; teto de canais imposto pela memória [M].

### Abordagem correta

Sync do v3 em stream direto para SQLite (FTS4, seguro na API 24) e UI por Paging lendo do banco.

## Passos de implementação

- [ ] Banco SQLite do catálogo com escrita em lote a partir do stream dos buckets.
- [ ] UI por Paging; busca por FTS4.
- [ ] Remover `catalog.json`, o cache de chunks v2 e o fallback v1.
- [ ] `Categorizer` e `ChannelGrouping` ficam só para o modo standalone de M3U próprio.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste instrumentado: sync de 75 mil cards sintéticos não passa de um teto de heap.
- [ ] Teste unitário: interromper o sync no meio mantém o banco anterior.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| PSS da home na MXQ | 157 MB (46 mil canais) | < 100 MB (75 mil canais) | `dumpsys meminfo`, build release, painel fechado |
| Catálogo em disco | ~81 MiB | < 40 MiB | `du` no app |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- Medição de memória só vale em aparelho físico, build release, com o painel de aparelhos fechado (skill `streamworks-android-devices`).
