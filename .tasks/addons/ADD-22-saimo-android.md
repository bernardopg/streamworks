---
id: ADD-22
title: "Android: lista do Saimo e fontes alternativas no aparelho"
status: Done
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S05
tags: [addons, android]
related_tasks: [ADD-05, ADD-15, ADD-19]
last_updated: 2026-12-27
---
## Descrição

A ADD-15 pôs a lista do Saimo e as fontes alternativas por título no servidor e no Hub. No Android falta: a opção "Saimo" no formulário "Sua lista ou conta", o rótulo certo no card (hoje sai "Lista M3U") e o conversor no modo sem servidor (`LocalListStore`), que só lê M3U.

## Passos de implementação

- [x] O endereço do Saimo entra pelo formulário que o aparelho já tem. Em vez de um terceiro modo no celular e na TV, o servidor lê como Saimo a pasta colada em "Lista M3U" quando ela falha como lista (`addon_lists.create`, `_folder_url`); o campo do aparelho diz "URL da lista (M3U, XSPF, PLS, JSON ou endereço do Saimo)". Vale para qualquer cliente, sem mudar o protocolo.
- [x] `AddonTitles`: rótulo "Lista do Saimo" para o tipo `saimo`.
- [x] Modo sem servidor: conversor de canais e rádios do Saimo em Kotlin (`ListFormats.parseSaimoChannels`/`parseSaimoRadios`), com `label`, `alts` e chaves ClearKey no `LocalListStore` (linhas antigas de 11 campos continuam lendo). A pasta colada em "Lista M3U" é lida como Saimo, e o card mostra "Lista do Saimo".
- [x] Formatos da ADD-19 (gzip, XSPF, PLS e JSON) no `LocalListStore`, com os mesmos limites: gzip com teto para o conteúdo aberto e recusa de gzip duplo, XSPF com `DOCTYPE` recusado, JSON lido objeto a objeto (`ListFormats`).
- [x] Dados da API Xtream no modo sem servidor: sinopse e capa do filme ao abrir a ficha (`get_vod_info`, 8 s de prazo). O id de guia não se aplica (o aparelho sem servidor não tem guia), e a ficha de série fica com o servidor: precisa da lista inteira de séries do painel (10 MB numa conta real).
- [x] Imagem `http` das listas (ADD-17) no contrato do aparelho: o pôster aceita `http` (`AddonContract`, igual ao `image_url` do servidor); o tráfego em claro já é permitido. Falta o `LocalListStore` guardar o logo `http` (modo sem servidor).
- [x] Seletor de streams do aparelho mostra o rótulo da fonte (qualidade, dublado, legendado). O nome do stream passa a ser o rótulo da fonte, no servidor e no aparelho; o seletor já mostra "lista · nome".
- [x] Acervo de filmes e séries do Saimo no aparelho sem servidor: fica só no modo com servidor, e a tela diz isso ("o acervo de filmes e séries do Saimo só entra pelo servidor do StreamWorks"). Decidido sem medir na caixa: são perto de 495 mil linhas em 185 arquivos, acima do teto de 300 mil itens do aparelho.

## Critérios de aceite

- [x] Lista sintética do Saimo adicionada pelo celular e pela TV; canal com duas fontes mostra as duas e toca a segunda. Conferido nos emuladores (celular API 37 e TV API 24), sem servidor: a primeira fonte responde 404 e a segunda toca sozinha.
- [x] Paridade com o servidor: os testes do aparelho (`ListFormatsTest`, `LocalAddonBackendTest`) usam os mesmos arquivos sintéticos dos testes do servidor e conferem os mesmos itens. São arquivos espelhados nos dois lados, não um vetor compartilhado.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, pytest 3.11 com cobertura (3.765 passed, TOTAL 99%), Hub `lint`/`typecheck`/`test:coverage`/`build`, `./gradlew testDebugUnitTest lintDebug assembleDebug` (251 testes, exit 0), site `npm test`/`build`, `tasks_check`, gitleaks na árvore.
- [x] Merge no `main` com o `CI ok` verde. PR #262, `6541f0ca`.

2026-12-12: primeira fatia, com servidor. O que resta é todo do modo sem servidor (`LocalListStore`): conversor do Saimo, formatos da ADD-19, dados da API Xtream, logo `http` e a medição na caixa de 1 GB; e o rótulo da fonte no seletor de streams do aparelho.

2026-12-12 (segunda fatia): modo sem servidor. Fica aberto só o critério de aparelho: adicionar a lista pelo celular e pela TV e tocar a segunda fonte de um canal.

2026-12-27: a conferência na TV achou quatro defeitos, corrigidos com teste em `TvFocusTest` e `VodSourcesTest`: campos de Addons prendiam as setas no teclado do sistema; o foco morria quando o item focado sumia (`FocusTrap` e Conexões); "Adicionar" perdia o foco ao se desabilitar e escondia o aviso; e "Continue assistindo" criava um cartão por fonte tentada.
