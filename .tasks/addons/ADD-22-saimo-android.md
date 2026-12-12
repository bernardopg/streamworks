---
id: ADD-22
title: "Android: lista do Saimo e fontes alternativas no aparelho"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S05
tags: [addons, android]
related_tasks: [ADD-05, ADD-15, ADD-19]
last_updated: 2026-12-12
---
## Descrição

A ADD-15 pôs a lista do Saimo e as fontes alternativas por título no servidor e no Hub. No Android falta: a opção "Saimo" no formulário "Sua lista ou conta", o rótulo certo no card (hoje sai "Lista M3U") e o conversor no modo sem servidor (`LocalListStore`), que só lê M3U.

## Passos de implementação

- [ ] Formulário do aparelho com o tipo "Saimo", chamando `POST /api/addons/lists` com `kind: "saimo"`.
- [ ] `AddonTitles`: rótulo "Lista do Saimo" para o tipo `saimo`.
- [ ] Modo sem servidor: porte do conversor (`addon_saimo.py`) para Kotlin, com os mesmos vetores de teste, e `alts`/`label` no `LocalListStore`.
- [ ] Formatos da ADD-19 (gzip, XSPF, PLS e JSON) no `LocalListStore`, com os mesmos limites.
- [ ] Dados da API Xtream da ADD-16 (id de guia, fichas de série e de filme) no modo sem servidor.
- [ ] Imagem `http` das listas (ADD-17): `AddonContract.httpsUrl` e `LocalListStore` deixam passar pôster e logo `http` (o tráfego em claro já é permitido no aparelho).
- [ ] Seletor de streams do aparelho mostra o rótulo da fonte (qualidade, dublado, legendado).
- [ ] Medir a carga do acervo (perto de 495 mil linhas) na caixa de 1 GB; se não couber, o acervo fica só no modo com servidor e a tela diz isso.

## Critérios de aceite

- [ ] Lista sintética do Saimo adicionada pelo celular e pela TV; canal com duas fontes mostra as duas e toca a segunda.
- [ ] Paridade com o servidor: os mesmos arquivos sintéticos dão os mesmos itens nos dois lados.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.
