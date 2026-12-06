---
id: ADD-01
title: "Contrato de addons: manifesto, recursos e vetores de teste"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, contract]
related_tasks: [ADD-02]
last_updated: 2026-12-06
---
## Descrição

Define o que é um addon válido e como cada resposta é lida, com as mesmas regras em Python (Control Room) e Kotlin (Android standalone). Contrato em [addons.md](../../docs/architecture/addons.md#contrato).

## Passos de implementação

- [ ] Módulo `src/addons/contract.py`: validação de `manifest.json` (id, versão, recursos, tipos, catálogos, `idPrefixes`, `behaviorHints`), limites de tamanho e de texto.
- [ ] Leitura tolerante de `catalog`, `meta`, `stream` e `subtitles`: campo desconhecido é ignorado; item inválido é descartado sem derrubar a resposta.
- [ ] Classificação de stream (`url`, `infoHash`, `externalUrl`, `ytId`) e saneamento de `proxyHeaders` pela lista de cabeçalhos permitidos.
- [ ] Mesmas regras em `apps/android/.../addons/AddonContract.kt`.
- [ ] Vetores de teste em JSON (`tests/fixtures/addons/`) lidos pelos testes Python e Kotlin; nenhum dado de addon real.
- [ ] Guarda de SSRF compartilhada: esquema, redirecionamento, faixas privadas, loopback, link-local e tailnet.

## Critérios de aceite

- [ ] Os dois validadores aceitam e rejeitam exatamente os mesmos vetores.
- [ ] Manifesto de 257 KiB, id inválido, `logo` em `http` e redirecionamento para outra origem são recusados com mensagem em pt-BR.
- [ ] Fuzz do parser de manifesto e de streams sem exceção não tratada.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
