---
id: CAT-04
title: "Gênero do pipeline com menos ruído na origem"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: Medium
milestone: M9
sprint: S04
tags: [catalog, pipeline, classification]
related_tasks: [CAT-03, PIPE-08]
last_updated: 2026-12-09
---
## Descrição

O gênero que o pipeline grava em cada entrada (`group-title` e o catálogo) é
o sinal mais fraco do índice: no run de 2026-12-09 havia 80 mil "movies" e 27
mil "science", e filmes com "combate" no nome viravam "sports". O índice
contorna isso com a precedência nova, mas a playlist publicada e o Android
offline ainda herdam o rótulo ruidoso.

## Passos de implementação

- [ ] Medir, por gênero do pipeline, quanto concorda com a categoria do índice
      (matriz de confusão no relatório do run).
- [ ] Usar o grupo da fonte e o tipo de conteúdo (VOD por extensão e por grupo
      "Filmes"/"Séries") antes da palavra do título no pipeline.
- [ ] Não promover "sports" a partir de palavra de luta ou automobilismo em
      título de filme.
- [ ] Teste com os casos de 2026-12-09 ("Alita Anjo de Combate", "American
      Thunder: Da NASCAR a Le Mans", rádios com "128 kbit/s").

## Critérios de aceite

- [ ] Concordância entre o gênero do pipeline e a categoria do índice acima de
      90% nas categorias temáticas, medida num run real.
- [ ] Nenhum VOD com grupo "Filmes" publicado como esporte.
