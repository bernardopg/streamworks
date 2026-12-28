---
id: CAT-00
title: "Épico: catálogo único de canais, classificado e em produção"
status: In Progress
assignee: bernardopg
priority: High
milestone: M9
sprint: S02
tags: [epic, catalog, classification]
related_tasks: [OPS-01, HUB-09]
last_updated: 2026-12-14
---
## Descrição

Todas as URLs de cada run, não só as validadas, num índice único com
categoria, país, qualidade, formato, saúde e classificação (+18), servido
igual ao Hub, ao PWA e ao Android. Cada canal vira um card com nome e logo, e
o usuário escolhe a fonte e a qualidade dentro dele, como num serviço de
streaming. O épico nasceu da revisão de 2026-12-09: Premiere, ESPN e SporTV
fora da prateleira, canais brasileiros perdidos e "bagunça de URLs perdidas".

Desenho e regras em [catalog.md](../../docs/operations/catalog.md):
famílias de canais, catálogo de referência, índice único, playlist por país e
liberação parcial do cofre.

## Passos de implementação

- [x] [CAT-01](CAT-01-merge-and-deploy.md): Mesclar e implantar classificação, referência, índice único, playlist por país e cofre parcial
- [x] [CAT-02](CAT-02-android-index.md): Android consome o índice único com os mesmos filtros do Hub
- [x] [CAT-03](CAT-03-profile-keywords-audit.md): Palavras-chave dos perfis e auditoria de classificação a cada run
- [x] [CAT-04](CAT-04-pipeline-genre-noise.md): Gênero do pipeline com menos ruído na origem
- [x] [CAT-05](CAT-05-real-broadcasters.md): Filtro de emissoras só com emissoras de verdade
- [x] [CAT-06](CAT-06-index-memory.md): Índice no host com memória e carga sob controle
- [x] [CAT-07](CAT-07-editions.md): Edições do mesmo canal: card por país ou card global
- [x] [CAT-08](CAT-08-android-display-names.md): Nomes de card no Android iguais aos do Hub
- [x] [CAT-09](CAT-09-cinema-order.md): Cinema e Programas abrem pelo que interessa, não por símbolos
- [x] [CAT-10](CAT-10-finished-sports-events.md): Esportes não mostra jogo encerrado e o contador não muda ao abrir
- [x] [CAT-11](CAT-11-channel-country-fixes.md): País certo para emissoras conhecidas
- [x] [CAT-12](CAT-12-overlapping-categories.md): América Latina e Canais Oficiais deixam de ser a mesma lista

## Critérios de aceite

- [ ] Todas as filhas `Done` ou descartadas com decisão registrada.
- [ ] Hub, PWA e Android mostram, para o mesmo filtro, o mesmo conjunto de canais.
- [ ] A auditoria de classificação de um run de produção não acha canal de
      família fora da prateleira nem rádio em prateleira de TV.
