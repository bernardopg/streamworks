---
id: ADD-01
title: "Contrato de addons: manifesto, recursos e vetores de teste"
status: Done
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, contract]
related_tasks: [ADD-02]
last_updated: 2026-12-07
---
## Descrição

Define o que é um addon válido e como cada resposta é lida, com as mesmas regras em Python (Control Room) e Kotlin (Android standalone). Contrato em [addons.md](../../docs/architecture/addons.md#contrato).

## Passos de implementação

- [x] Módulo `src/addons/contract.py`: validação de `manifest.json` (id, versão, recursos, tipos, catálogos, `idPrefixes`, `behaviorHints`), limites de tamanho e de texto. — feito em `src/addon_contract.py` (o `src/` é de módulos planos).
- [x] Leitura tolerante de `catalog`, `meta`, `stream` e `subtitles`: campo desconhecido é ignorado; item inválido é descartado sem derrubar a resposta. — `parse_catalog`, `parse_meta`, `parse_streams`, `parse_subtitles`.
- [x] Classificação de stream (`url`, `infoHash`, `externalUrl`, `ytId`) e saneamento de `proxyHeaders` pela lista de cabeçalhos permitidos. — `classify_stream` e `sanitize_playback_headers`.
- [x] Mesmas regras em `apps/android/.../addons/AddonContract.kt`. — manifesto, catálogos, recursos, `behaviorHints`, classificação e leitura de stream, legendas e cabeçalhos pela mesma lista (`StreamHeaders`).
- [x] Vetores de teste em JSON (`tests/fixtures/addons/`) lidos pelos testes Python e Kotlin; nenhum dado de addon real. — `AddonContractVectorsTest.kt` lê os mesmos arquivos que `tests/test_addons.py`.
- [x] Guarda de SSRF compartilhada: esquema, redirecionamento, faixas privadas, loopback, link-local e tailnet. — lado Python em `src/addon_fetch.py`; o Kotlin fica com a ADD-05.

## Critérios de aceite

- [x] Os dois validadores aceitam e rejeitam exatamente os mesmos vetores. — 12 manifestos e 14 streams, com as mesmas mensagens de recusa.
- [x] Manifesto de 257 KiB, id inválido, `logo` em `http` e redirecionamento para outra origem são recusados com mensagem em pt-BR. — `tests/test_addons.py` e `tests/fixtures/addons/manifest_vectors.json`.
- [x] Fuzz do parser de manifesto e de streams sem exceção não tratada. — `test_parsers_survive_garbage`; fuzzing contínuo fica na ADD-14.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-07: lado Python pronto e coberto (97% nos quatro módulos). Vetores em
`tests/fixtures/addons/` ainda são lidos só pelo Python: o validador Kotlin
(`AddonContract.kt`) e a leitura dos mesmos vetores entram com a ADD-05.

2026-12-08 (add-ons reais): duas regras do desenho não resistiram aos addons
oficiais. O OpenSubtitles publica o logo em `http`: recusar a instalação por
isso não protege ninguém, então o logo é só descartado. Os catálogos do
Cinemeta redirecionam para um CDN em outro host: o redirecionamento passa a
ser seguido (três saltos), com cada salto conferido como o primeiro. O
critério "logo em http e redirecionamento para outra origem são recusados"
deixou de valer nesses dois pontos.

2026-12-08: validador Kotlin (`apps/android/app/src/main/java/com/streamworks/android/addons/AddonContract.kt`)
com os mesmos vetores e mensagens do Python. Quem o usa é o modo standalone (ADD-05).
