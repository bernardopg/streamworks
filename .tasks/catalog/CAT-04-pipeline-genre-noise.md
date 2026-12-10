---
id: CAT-04
title: "Gênero do pipeline com menos ruído na origem"
status: Done
assignee: bernardopg
parent: CAT-00
priority: Medium
milestone: M9
sprint: S04
tags: [catalog, pipeline, classification]
related_tasks: [CAT-03, PIPE-08]
last_updated: 2026-12-10
---
## Descrição

O gênero que o pipeline grava em cada entrada (`group-title` e o catálogo) é
o sinal mais fraco do índice: no run de 2026-12-09 havia 80 mil "movies" e 27
mil "science", e filmes com "combate" no nome viravam "sports". O índice
contorna isso com a precedência nova, mas a playlist publicada e o Android
offline ainda herdam o rótulo ruidoso.

## Passos de implementação

- [x] Medir, por gênero do pipeline, quanto concorda com a categoria do índice
      (matriz de confusão no relatório do run): o builder grava
      `genre_agreement` no `channel_index.db` e a auditoria de cada run traz
      `pipeline_agreement` em `classification-audit.json`.
- [x] Usar o grupo da fonte e o tipo de conteúdo (VOD por extensão e por grupo
      "Filmes"/"Séries") antes da palavra do título no pipeline:
      `classify_genre` decide por rádio, grupo de filme ou série, título,
      grupo e fonte, nessa ordem.
- [x] Não promover "sports" a partir de palavra de luta ou automobilismo em
      título de filme (VOD por atributo ou extensão `.mp4`/`.mkv`/...).
- [x] Teste com os casos de 2026-12-09 ("Alita Anjo de Combate", "American
      Thunder: Da NASCAR a Le Mans", rádios com "128 kbit/s"):
      `tests/test_pipeline_genre.py`, 15 de 26 casos reprovam no código
      antigo.

## Critérios de aceite

- [x] Concordância entre o gênero do pipeline e a categoria do índice acima de
      90% nas categorias temáticas, medida num run real: run `48dc5477`
      (199.597 URLs), 97,8% no total; Esportes 93,7%, Notícias 95,2%, Filmes e
      Séries 98,7%, Infantil 95,4%, Música 92,5%, Religiosos 97,1%. Antes:
      Esportes 88%, Notícias 88%, Infantil 51%, Música 49%, Religiosos 86%.
- [x] Nenhum VOD com grupo "Filmes" publicado como esporte: 0 de 50.750
      entradas de grupo de filme no run `48dc5477` (eram 150).

## Notas

- 2026-12-10: medido aplicando `classify_genre` às entradas do
  `normalized.m3u` do run publicado (título original do `tvg-name`, sem o
  sufixo " • Grupo" do nome de exibição) contra a categoria de cada URL no
  `channel_index.db` do mesmo run. O daily seguinte grava a matriz no índice
  e a auditoria do post-publish passa a mostrar o número a cada run.
- A divergência que sobra vem do índice ou da base de referência (AXN e Sony
  Channel em Filmes, MTV de um programa só em Entretenimento), registrada em
  `BUGS.md`.
