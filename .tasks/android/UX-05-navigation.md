---
id: UX-05
title: "Navegação: barra inferior no celular, trilho no tablet e operação em Configurações"
status: To Do
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S04
tags: [android, design, navigation]
related_tasks: [UX-04, ATV-05]
last_updated: 2026-12-09
---
## Descrição

O drawer lateral é a navegação principal e mistura "Operações" com Favoritos
e categorias. Quem assiste precisa de poucas seções fixas; operação e
diagnóstico vão para Configurações.

## Passos de implementação

- [ ] Barra inferior: Início, Ao vivo, Filmes e Séries, Minha lista, Buscar.
- [ ] Tablet com trilho lateral; TV com o trilho focável de ATV-05 (mesmo modelo de destinos).
- [ ] Configurações reúne servidor, fontes, sincronização, diagnóstico e operações.
- [ ] Voltar previsível entre seções; estado de rolagem preservado por seção.
- [ ] Atalhos e intents existentes (`OPEN_CATEGORY`, `OPEN_FAVORITES`, `OPEN_RECENTS`) continuam funcionando.

## Critérios de aceite

- [ ] Testes Compose de navegação entre as cinco seções e dos atalhos.
- [ ] Nenhuma tela de operação acessível pela navegação principal.
