---
id: UX-05
title: "Navegação: barra inferior no celular, trilho no tablet e operação em Configurações"
status: Done
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S04
tags: [android, design, navigation]
related_tasks: [UX-04, ATV-05]
last_updated: 2026-12-27
---
## Descrição

O drawer lateral é a navegação principal e mistura "Operações" com Favoritos
e categorias. Quem assiste precisa de poucas seções fixas; operação e
diagnóstico vão para Configurações.

## Passos de implementação

- [x] Barra inferior: Início, Ao vivo, Cinema, Minha lista, Buscar.
- [x] Tablet com trilho lateral; TV com o trilho focável de ATV-05 (mesmo modelo de destinos).
- [x] Configurações reúne servidor, fontes, sincronização, diagnóstico e operações.
- [x] Voltar previsível entre seções; estado de rolagem preservado por seção.
- [x] Atalhos e intents existentes (`OPEN_CATEGORY`, `OPEN_FAVORITES`, `OPEN_RECENTS`) continuam funcionando.

## Critérios de aceite

- [x] Testes Compose de navegação entre as cinco seções e dos atalhos.
- [x] Nenhuma tela de operação acessível pela navegação principal.

- 2026-12-27: `TouchNavigation.kt` guarda os cinco destinos, a rolagem de cada
  seção e a sessão do Cinema por 30 minutos. A gaveta saiu. "Minha lista" junta
  favoritos e recentes, e os dois atalhos do sistema levam a ela. A TV mantém o
  trilho da ATV-05. Na mesma mudança, o Voltar das fontes na ficha da TV passou
  a devolver o foco a Assistir.
- Testes: `TouchNavigationTest` (JVM e Compose) cobre as cinco seções, o voltar,
  a rolagem, os atalhos e a ausência de operações fora de Configurações.
  O tablet foi conferido só pela configuração do Compose, sem aparelho. A
  gravação de debug no emulador ficou em 21 a 31 fps e não prova fluidez; a
  medida em release fica com a UX-10.
