---
id: ADD-17
title: "Capas e sinopses para títulos de lista sem arte (TMDB pelo título)"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S05
tags: [addons, vod, hub]
related_tasks: [ADD-15, ADD-16]
last_updated: 2026-12-12
---
## Descrição

Filmes e séries de lista M3U e do acervo do Saimo (ADD-15) chegam sem capa: o card mostra só o nome. O servidor já tem o enriquecimento do VOD por TMDB (`vod_metadata.db`, usado pelo catálogo do pipeline). Falta usar o mesmo cache para os títulos das listas do usuário, pelo nome e pelo ano.

## Passos de implementação

- [ ] Proxy de imagem para capas e logos `http://` das listas: na conta Xtream conferida em 2026-12-12, 2.125 de 2.281 canais e perto de 100 mil títulos ficam sem imagem só porque a URL não é `https`. Mesmas defesas do proxy de logos (host público, tamanho, tipo de conteúdo).
- [ ] Levantar o que o enriquecimento do VOD expõe (chave por título e ano, orçamento por execução, cache) e definir uma consulta só de leitura para as listas.
- [ ] Na prévia e na ficha dos itens de lista sem `logo`: capa, sinopse, ano e gêneros do cache, casando por título normalizado e ano ("Nome (2015)").
- [ ] Título fora do cache entra numa fila com orçamento próprio, sem travar a resposta da página; a capa aparece na próxima abertura.
- [ ] Sem chave do TMDB configurada, nada muda e nada falha.

## Critérios de aceite

- [ ] Lista sintética com filmes e séries conhecidos do cache mostra capa e sinopse; título desconhecido segue só com o nome.
- [ ] Homônimos de anos diferentes não trocam de capa (o ano decide).
- [ ] O orçamento de consultas por execução é respeitado e medido em teste.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- A AUD-26 (chave da ficha sem o ano) e a AUD-27 (casamento com o TMDB falha em títulos grandes) tratam do mesmo casamento no pipeline; reusar o que sair delas.
