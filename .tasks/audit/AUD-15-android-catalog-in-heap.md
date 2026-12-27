---
id: AUD-15
title: "Android monta o catálogo inteiro no heap"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-2]
related_tasks: [AUD-39, CAT-02, AUD-14]
last_updated: 2026-12-27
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
- 2026-12-13, caixa, release 1.24.0: PSS de 143 MB e heap Java de 105 MB com 22.275 cards; 50 MB e 15 MB com 1.288 cards do Brasil; carga do cache de 10,5 s contra 1,3 s. `catalog-v2-chunks` em 113 MB e `catalog.json` em 39 MB. Tabela em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md). O recorte por país ([ATV-14](../android/ATV-14-country-scope-catalog.md)) e a poda do cache ([ATV-15](../android/ATV-15-catalog-cache-hygiene.md)) entram antes; a [CAT-02](../catalog/CAT-02-android-index.md) (rotas paginadas do índice único) pode dispensar o banco local no modo conectado, e a decisão entre as duas fica para o planning do S03.

- 2026-12-26: o cliente Android lê o v3 por partes (16 buckets por SHA-256), guarda só as partes do catálogo atual e troca o catálogo depois da gravação. Com uma parte de 16 alterada, 2.155 bytes contra 6.607 do v2 na fixture. Servidor sem v3 ou com v3 que não confere volta ao v2; o v1 saiu. Com o índice real, a maior parte tem 0,64 MiB e o cliente lê 5.428 canais (5.001 no recorte BR) sem erro. O banco SQLite e o Paging não entraram, e a memória ainda não foi medida na caixa.

- 2026-12-27: parte da memória não era o catálogo. O cache de imagens do nível `LOW` podia chegar a 77 MB na caixa, porque o Coil conta os 15% sobre o `largeHeap`. Com o teto em 29 MB, 533 capas do Cinema no emulador de TV caem de 133 para 105 MB de PSS ([android-benchmarks.md](../../docs/platforms/android-benchmarks.md)). Na caixa com a 1.27.1 tocando, o PSS era de 146 a 152 MB. O próximo passo é medir lá com a correção e o v3, antes de decidir se o banco SQLite ainda vale: o catálogo publicado caiu de 22 mil para 5 mil cards.

- 2026-12-27, caixa, build release com o v3 e a correção do cache: PSS da home de 77 a 81 MB (meta: menos de 100 MB) e 22 MB de arquivos no aparelho (meta: menos de 40 MiB). No Cinema o heap Java para em 72 MB; antes passava de 119 MB e seguia subindo ([android-benchmarks.md](../../docs/platforms/android-benchmarks.md)).
- **Decisão:** o banco SQLite com FTS4 e o Paging sobre ele não entram. A auditoria os pediu por causa de 46 mil canais e 157 MB na home; o catálogo publicado tem hoje cerca de 5 mil cards no recorte BR e 7 mil no total, e a home cabe na meta sem eles. O fallback v1, que era o OOM certo, já saiu. Os passos do banco e o teste de 75 mil cards ficam sem marcar porque foram descartados, não feitos. Reabrir se o catálogo do aparelho passar de 20 mil cards ou a home passar de 100 MB na caixa: com 22 mil cards ela media 143 MB em 2026-12-13.
