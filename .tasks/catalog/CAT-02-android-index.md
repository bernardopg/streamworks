---
id: CAT-02
title: "Android consome o índice único com os mesmos filtros do Hub"
status: In Progress
assignee: bernardopg
parent: CAT-00
priority: High
milestone: M9
sprint: S02
tags: [catalog, android, api]
related_tasks: [ATV-11, UX-05]
last_updated: 2026-12-14
---
## Descrição

O Android ainda agrupa e classifica sozinho a partir do catálogo móvel. Com o
índice único no servidor, o app conectado deve pedir as mesmas rotas do Hub e
mostrar os mesmos filtros (país, categoria, qualidade, formato, saúde e
classificação). O modo sem servidor continua com a classificação local, que
já usa o mesmo registro de famílias.

## Passos de implementação

- [ ] Cliente das rotas `/api/categories`, `/api/channel-groups` (com `facets`)
      e `/api/category-brands` no modo conectado.
- [ ] Filtros na tela de categoria, no celular e na TV (D-pad), com os padrões
      "Funcionando" e "Livre".
- [ ] Seletor de fonte com a bandeira da edição e a saúde, como no Hub.
- [ ] Sem índice no servidor (ou com servidor antigo), cair no catálogo móvel.
- [ ] Testes unitários do cliente e de UI do filtro.

## Critérios de aceite

- [ ] Esportes + Brasil traz o mesmo conjunto no Hub e no Android para o mesmo run.
- [ ] Na caixa de TV, os filtros funcionam só com o controle remoto.
- [ ] Gates do Android verdes.

## Notas

- 2026-12-13: medição na caixa em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md). O catálogo inteiro no heap custa 105 MB; as rotas paginadas desta tarefa tiram esse custo no modo conectado. A [ATV-14](../android/ATV-14-country-scope-catalog.md) entrega o recorte por país no contrato atual enquanto esta não entra.
- 2026-12-14: a análise da fase 1 parou num bloqueio. As três rotas não saíam
  pelo gateway (404) e, fora dele, não conferiam o token do aparelho. Entraram
  na lista de leituras do app: pelo gateway exigem o bearer do aparelho, só em
  GET; na LAN nada muda (`test_gateway_app_reads_require_catalog_token`,
  `test_docker_gateway_marks_app_reads_and_drops_control_credentials`).
  `/api/channel-groups/lookup` não sai pelo gateway.
- 2026-12-14: servidor sem índice não responde 404 nessas rotas: cai nos
  handlers antigos, com outro formato. O critério de capacidade do app é
  `source == "channel_index"` na resposta; `category=destaque` não traz
  `source` e não serve de sonda.
- 2026-12-14: plano em duas fases. Fase 1: cliente das rotas, critério de
  capacidade e conversão para os modelos da tela, com testes. Fase 2: ligar
  na tela, filtros no celular e na TV e seletor de fonte.
