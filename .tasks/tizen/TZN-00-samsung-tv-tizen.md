---
id: TZN-00
title: "Épico: StreamWorks na TV Samsung (Tizen), começando pela Q80AA"
status: To Do
assignee: bernardopg
priority: Medium
milestone: M12
sprint: S14
tags: [epic, tizen, tv, distribution]
related_tasks: [ATV-05, ATV-06, HUB-00]
last_updated: 2026-12-10
---
## Descrição

Levar o StreamWorks para TVs Samsung. A TV de referência é a do dono: QLED
Q80AA de 55", modelo 2021, Tizen 6.0. TV Samsung não roda APK: o único
formato instalável por terceiros é o web app Tizen (`.wgt`), um pacote
HTML/JS assinado com certificado Samsung. Fora da Samsung Apps (loja, com
revisão), a instalação é pelo modo desenvolvedor da TV com o Tizen Studio ou a
CLI `tizen`, com um certificado de distribuidor que lista o DUID da TV.

O app é um cliente 10-foot da mesma família do Hub: navegação só pelas setas
do controle, player com `webapis.avplay` (HLS, TS e HEVC por hardware) e o
mesmo índice único do catálogo.

## Passos de implementação

- [ ] [TZN-01](TZN-01-dev-env-certificates.md): Ambiente Tizen, modo desenvolvedor da Q80AA e certificados Samsung
- [ ] [TZN-02](TZN-02-app-format-decision.md): Decidir o formato do app e como a TV alcança o servidor
- [ ] [TZN-03](TZN-03-10foot-ui-remote.md): Interface 10-foot e teclas do controle remoto da Samsung
- [ ] [TZN-04](TZN-04-avplay-player.md): Player com `webapis.avplay` e fallbacks
- [ ] [TZN-05](TZN-05-package-install-ci.md): Empacotamento `.wgt`, instalação por script e build no CI
- [ ] [TZN-06](TZN-06-q80aa-validation.md): Validação na Q80AA: zapping, desligar e religar, memória

## Critérios de aceite

- [ ] Todas as filhas `Done`.
- [ ] O app instalado na Q80AA abre um canal ao vivo e um VOD só com o controle remoto.
- [ ] O app continua instalado depois de desligar a TV da tomada.
- [ ] Nenhum certificado `.p12`, senha, DUID, conta Samsung ou IP da TV no Git.

## Notas

- Publicar na Samsung Apps (Seller Office) exige revisão de conteúdo; um app
  de IPTV com fontes de terceiros não deve passar. O plano é só instalação
  pessoal pelo modo desenvolvedor ou pela TizenBrew.
