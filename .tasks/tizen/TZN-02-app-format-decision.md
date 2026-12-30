---
id: TZN-02
title: "Decidir o formato do app Tizen e como a TV alcança o servidor"
status: To Do
assignee: bernardopg
parent: TZN-00
priority: Medium
milestone: M12
sprint: S14
tags: [tizen, tv, architecture, decision]
related_tasks: [TZN-01, TZN-03, TZN-04]
last_updated: 2026-12-30
---
## Descrição

Escolher o que vai dentro do `.wgt` e como ele chega ao servidor do
StreamWorks. A TV não roda o cliente do Tailscale, então ela precisa alcançar
o servidor pela LAN ou por HTTPS público.

Candidatas:

1. **`.wgt` completo:** a UI 10-foot empacotada no próprio pacote. Funciona
   offline do servidor de UI, mas cada atualização exige reinstalar e
   reassinar pela máquina de desenvolvimento.
2. **`.wgt` fino:** um carregador que abre a UI servida pelo Control Room.
   Atualiza junto com o servidor; depende de a TV alcançar o servidor e de a
   UI funcionar no motor web antigo da TV.
3. **Módulo da TizenBrew:** a TizenBrew é instalada uma vez e carrega
   módulos web do GitHub ou do npm; atualizar o app não exige reassinar.
   Depende de um projeto da comunidade.

## Passos de implementação

- [ ] Ver no aparelho a versão do motor web (user agent) e o que ele aceita: ES2017+, `fetch`, MSE, `<video>` com hls.js.
- [ ] Medir o acesso da TV ao servidor pela LAN (gateway do host de publicação) e decidir HTTP na LAN ou HTTPS.
- [ ] Prova de conceito das três candidatas com uma tela e um player.
- [x] Decidir se a UI é a do Hub com modo TV ou uma UI própria leve (o Hub completo pode pesar demais para a TV).
- [x] Registrar a decisão em `docs/platforms/samsung-tizen.md`.

## Critérios de aceite

- [ ] Decisão registrada com o motivo, a versão do motor web medida e o caminho de rede escolhido.
- [ ] Prova de conceito da escolhida tocando um canal na Q80AA.

## Notas

- Recomendação inicial: `.wgt` fino ou módulo da TizenBrew, para não
  reassinar a cada release; o `.wgt` completo fica como plano B se a TV não
  alcançar o servidor de forma confiável.
- O `config.xml` precisa de `<access origin="*" subdomains="true"/>` e do
  privilégio `http://tizen.org/privilege/internet` para buscar o catálogo.

2026-12-30. Escolha registrada no guia. Widget e módulo compartilham a interface. Testamos em Chromium com Control Room temporário e Caddy 2.11.9. O motor M76 é referência da Samsung. Faltam a medição e a conectividade da TV.
