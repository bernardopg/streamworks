---
id: ATV-15
title: "Cache do catálogo no aparelho: poda de chunks e fim do fallback v1 em memória"
status: Done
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

- [x] Teste de regressão que falha hoje: cache local ilegível + manifesto 304 não pode chamar o v1; deve refazer o v2 sem `If-None-Match`. Evidência: `v2_unreadableLocalCacheRefetchesV2WithoutEtagAndNeverAsksV1` falhou no código anterior com `expected:<[/api/catalog-v2/manifest]> but was:<[/api/catalog-v2/manifest, /api/catalog-snapshot]>` e passa com a correção.
- [x] Poda por run: manter só os chunks do manifesto atual (e os do anterior enquanto o novo não fecha). Evidência: `v2_keepsOnlyTheCurrentRunChunksAfterThreeRuns`, `v2_reusesUnchangedChunkAndDropsTheOneThatLeftTheManifest` e `v2_interruptedSyncKeepsPreviousRunChunksAndEtag`.
- [x] ETag só vale junto do snapshot que ele descreve. Evidência: ETag gravado com o run e enviado só com o snapshot completo desse run (`v2_legacyEtagFileWithoutRunCostsOneRefetchThenSteady304`, `v2_etagOfAnotherRunIsNotSent`, `v2_304WithoutUsableSnapshotRetriesOnceWithoutEtag`, `v2_304ForAnotherRunThanTheOneInMemoryRetriesWithoutEtag`). Apagar o ETag em `loadCached` não foi preciso; ver Notas.
- [x] Fallback v1 só para servidor sem v2 e decodificado em stream, com limite de 64 MiB nos bytes descomprimidos. Evidência: `v2_interruptedSyncKeepsPreviousRunChunksAndEtag` (falha no meio do v2 não pede o v1), `v2_304ToAnUnconditionalRequestIsAServerFailure`, `v1_refusesDeclaredLengthAboveTheLimit`, `v1_refusesBodyAboveTheLimitMidStreamWithoutContentLength` e `v1_gzipBodyIsDecodedAndTheLimitCountsDecompressedBytes`.
- [x] Registrar em `.tasks/testing/BUGS.md` com o teste de regressão. Evidência: entrada "Cache local ilegível no Android fazia o app pedir o catálogo v1 inteiro em memória".

## Critérios de aceite

- [x] Depois de três sincronizações com runs diferentes, `catalog-v2-chunks` não passa de 1,2× o tamanho do run atual (teste unitário e conferência na caixa). Teste `v2_keepsOnlyTheCurrentRunChunksAfterThreeRuns`. Na caixa, 2026-12-13: a primeira sincronização do build novo apagou 162 arquivos (74,5 MB) e o diretório foi de 115 MB em 256 arquivos para 42 MB em 94, só o run atual. Três runs seguidos na caixa não foram feitos: não publiquei runs só para o teste.
- [x] Cache local corrompido na caixa: o app volta com o catálogo sem OOM e sem pedir o v1. 2026-12-13, release deste ramo: `catalog.json` truncado pela metade e recorte da tela inicial apagado; o diagnóstico mostra `cache_load_failed` e, 71 s depois, `published_snapshot_loaded` com 47.255 canais, sem evento do v1; nenhum crash no logcat; pico de heap Java de 117 MB e PSS de 158 MB.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `./gradlew testDebugUnitTest lintDebug assembleDebug` e `assembleRelease`, `check_android_release_config`, `check_release_metadata`, `tasks_check`, pytest de higiene, site `npm test` e `build`.
- [x] Merge no `main` com o `CI ok` verde. PR #168, merge `dc99588`.

## Notas

Decisões de 2026-12-13 (implementação e revisão, só testes na JVM; nada
conferido em aparelho ainda):

- O ETag e o run ficam no mesmo arquivo (`catalog-v2-manifest.etag`: ETag na
  primeira linha, run na segunda), numa gravação só. Arquivo antigo, de uma
  linha, não confere com run nenhum e custa uma sincronização sem download
  (os chunks do disco conferem pelo SHA-256).
- O cliente só envia `If-None-Match` com snapshot `published`, não parcial e
  do run gravado. O 304 só devolve o snapshot em memória se ele ainda for do
  run do ETag enviado; senão o cliente apaga o ETag e refaz o manifesto uma
  vez sem o cabeçalho. 304 a um pedido sem `If-None-Match` é falha de
  servidor.
- `CatalogRepository.loadCached` não apaga o ETag quando o `catalog.json` não
  abre. A regra do par ETag e run já cobre o caso: sem snapshot completo em
  memória o cabeçalho não sai. E o gancho também dispararia em
  `OutOfMemoryError` e em cancelamento, que não dizem nada sobre o arquivo.
- Depois de todos os chunks do manifesto novo conferidos, a poda vem antes da
  gravação do ETag. Falha ao gravar o ETag apaga o arquivo, fica no
  diagnóstico (`manifest_etag_write_failed`) e o snapshot é devolvido assim
  mesmo. Manifesto sem ETag apaga o ETag guardado.
- O corpo do chunk leva o `run_id` (`_catalog_v2_generation`), então o hash
  muda a cada run: reaproveitar chunk entre runs não acontece com o contrato
  atual. O reaproveitamento vale dentro do run (cache local ilegível, ETag
  antigo, sincronização retomada). Por isso o disco guarda dois runs durante
  a sincronização e um depois dela.
- A poda apaga os `.json` fora do manifesto e todo `.tmp`: o repositório roda
  uma sincronização por vez, então `.tmp` que sobra é órfão. Só arquivos
  regulares com essas extensões, direto no diretório; outros arquivos e
  subdiretórios ficam. `V2_CACHE_MAX_FILES` saiu.
- O v1 só é pedido quando o manifesto responde 404, 406, 501 ou 503. Outra
  falha do v2 fica com o erro do v2 e não pede o v1. Host inalcançável segue
  sem tentar o v1.
- O v1 é decodificado em stream (`decodeFromStream`), sem `ByteArray` nem
  `String` do corpo inteiro, que era o caminho do `OutOfMemoryError`. O
  limite de 64 MiB conta os bytes descomprimidos; `Content-Length` acima dele
  é recusado antes da leitura. O gzip transparente do OkHttp continua. Um
  limite menor por aparelho foi descartado na revisão: desligava o v1 para o
  catálogo real de ~40 MB em todo aparelho.
- O `run_id` do manifesto precisa casar com
  `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$` e não pode conter `..`, antes de
  qualquer URL de chunk: `../x` gerava pedido fora de `chunks/`.
- Pendente na caixa: os dois critérios de aceite de aparelho, com a bancada
  da ATV-13.
