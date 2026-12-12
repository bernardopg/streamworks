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

- [x] Proxy de imagem para capas e logos `http://` das listas. A lista guarda a imagem `http`; `addon_contract.image_url` a deixa passar em pôster, fundo e miniatura; o Hub pede por `/api/logo-proxy` (`listImage`); o proxy só atende URL da tabela `images` (`ListStore.image_allowed`, 0,2 ms por consulta). Conta real em 2026-12-12: canais com logo de 156 para 2.075 de 2.281, filmes de 25.046 para 33.854 de 33.854, séries todas; 52.597 imagens no índice.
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
- Medição de 2026-12-12 numa conta Xtream real, pela API do painel, a partir da máquina de cálculo:
  - canais: 2.281 no total, 206 sem imagem, 1.919 com imagem `http://`; amostra de 60 das `http`, 59 respondem imagem;
  - filmes: 33.738 no total, 80 sem imagem, 8.696 com `http://`; amostra 50/60;
  - séries: 10.024 no total, 6 sem imagem, 2.423 com `http://`; amostra 60/60.
  - Trocar `http` por `https` no mesmo host não serve: dos 7 hosts de imagem `http`, só 2 (18 itens) respondem em `https`.
  - Conclusão: nessa conta o proxy de imagem recupera perto de 13 mil imagens; a consulta ao TMDB só faria diferença para menos de 300 títulos. O proxy vem primeiro.
- Desenho do proxy (feito em 2026-12-12, opção escolhida pelo dono por ser a mais leve): a tela carrega o pôster direto (`<img src>`), e o contrato (`addon_contract._https_url`) descarta imagem que não é `https`. O caminho é (1) a lista guardar a imagem `http`, (2) o contrato deixar passar `http` em pôster, fundo e miniatura, (3) o Hub e o Android pedirem imagem `http` por `/api/logo-proxy`, e (4) o proxy autorizar a URL que está em `items.logo` ou em `details` do banco das listas, com índice próprio.
