---
id: ATV-15
title: "Cache do catálogo no aparelho: poda de chunks e fim do fallback v1 em memória"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S02
tags: [android, catalog, storage, memory]
related_tasks: [AUD-15, ATV-14]
last_updated: 2026-12-13
---
## Descrição

Achados de 2026-12-13 na caixa (release 1.24.0) e na leitura de
`PublishedCatalogClient.kt` e `CatalogRepository.kt`:

- `files/catalog-v2-chunks` ocupava 113 MB para um catálogo de ~40 MB.
  `pruneChunkCache` só apaga além de 256 arquivos (`V2_CACHE_MAX_FILES`), e um
  run tem poucas dezenas de chunks: chunks de runs antigos nunca saem.
- `catalog.json` (39 MB) duplica no disco o que os chunks já guardam.
- Se o cache local falhar ao abrir (arquivo truncado) e o manifesto responder
  304, `fetchPublishedSnapshotV2` devolve `null` (o snapshot em memória é
  parcial) e o app cai em `fetchPublishedSnapshotV1`, que lê até 64 MiB em
  `ByteArray` e converte em `String`. Na caixa isso é o caminho de OOM
  descrito na AUD-15. Lido no código, não reproduzido.

## Passos de implementação

- [ ] Teste de regressão que falha hoje: cache local ilegível + manifesto 304 não pode chamar o v1; deve refazer o v2 sem `If-None-Match`.
- [ ] Poda por run: manter só os chunks do manifesto atual (e os do anterior enquanto o novo não fecha).
- [ ] ETag só vale junto do snapshot que ele descreve: apagar o ETag quando o cache local não carrega.
- [ ] Fallback v1 só com `Content-Length` conhecido e abaixo de um teto por `memoryClass`; acima disso, erro de servidor com mensagem clara.
- [ ] Registrar em `.tasks/testing/BUGS.md` com o teste de regressão.

## Critérios de aceite

- [ ] Depois de três sincronizações com runs diferentes, `catalog-v2-chunks` não passa de 1,2× o tamanho do run atual (teste unitário e conferência na caixa).
- [ ] Cache local corrompido na caixa: o app volta com o catálogo sem OOM e sem pedir o v1.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.
