---
id: ADD-14
title: "Addons: testes de contrato, fuzzing, E2E e documentação de uso"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
sprint: S11
tags: [addons, testing, docs]
related_tasks: [ADD-05, COV-12, COV-15]
last_updated: 2026-12-27
---
## Descrição

Addon é entrada não confiável vinda da rede. Esta tarefa acompanha as outras e fecha o épico.

## Passos de implementação

- [x] Servidor de addon sintético reutilizável (`tests/support/addon_server.py`): respostas válidas, lentas, enormes, inválidas e maliciosas.
- [x] Fuzz de manifesto, streams e legendas no Python (Hypothesis/atheris já usados em COV-15) e no Kotlin.
- [ ] E2E: instalar → fileira → ficha → tocar, no Hub (Playwright) e no Android (emulador TV API 24 e caixa).
- [x] Testes de SSRF: IP privado, loopback, link-local, tailnet, DNS que muda (rebinding) e redirecionamento.
- [x] Documentação: `docs/platforms/*`, guia do usuário no site, aviso legal e de privacidade.
- [x] Pisos de cobertura dos módulos novos em `tools/coverage/floors.json`.

## Critérios de aceite

- [ ] Nenhuma resposta sintética maliciosa derruba o Control Room, o Hub ou o app.
- [ ] Fluxo E2E verde no CI (Hub) e gravado na caixa de referência.
- [ ] Documentação publicada e todas as filhas `Done`.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

- 2026-12-26: `tests/support/addon_server.py` responde certo, lento, enorme, inválido e malicioso. SSRF coberto para IP privado, loopback, link-local, tailnet, DNS que muda e redirecionamento; um `Location` malformado dava HTTP 500 e agora é recusado. Hypothesis cobre os documentos em Python. Faltam o fuzz em Kotlin, o E2E e a documentação.

- 2026-12-27: `apps/hub/e2e/addons.spec.ts` instala um addon sintético no servidor real, abre a fileira e a ficha e toca o vídeo; também cobre endereço que não é manifesto, addon que responde lixo e DASH com ClearKey. O guia do usuário, com privacidade e limites, é `docs/integrations/addons.md`, publicado no site; o aviso legal está no README. Os módulos de addon entram nos pisos de `pipeline`, `control-room` e `hub-ui`, já no teto das metas atuais.

- 2026-12-27: `AddonContractFuzzTest.kt` faz o fuzz do lado Kotlin, com semente fixa: manifesto, streams, legendas e listas alterados ao acaso, sem exceção que escape do contrato.

- 2026-12-27: `AddonFlowTest.kt` instala um addon sintético pela tela, vê a fileira apesar de outro addon que responde lixo, abre a ficha e toca até a imagem andar. Passou no emulador de celular (API 37) e no de TV (API 24), onde o endereço é digitado com o controle no teclado da tela. Falta gravar o fluxo na caixa de referência.
