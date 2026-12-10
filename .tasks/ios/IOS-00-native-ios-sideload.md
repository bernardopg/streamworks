---
id: IOS-00
title: "Épico: app nativo para iOS por sideload (SideStore e iLoader, reassinatura pelo Tailscale)"
status: To Do
assignee: bernardopg
priority: Medium
milestone: M11
sprint: S13
tags: [epic, ios, distribution]
related_tasks: [HUB-02, HUB-08, COV-14, CAT-02]
last_updated: 2026-12-10
---
## Descrição

Cliente nativo do StreamWorks para iPhone e iPad, distribuído **sem conta
paga do Apple Developer Program**. O CI gera um `.ipa` sem assinatura; a
instalação usa a SideStore no aparelho e o iLoader no computador, e a
reassinatura a cada 7 dias (limite da Apple ID gratuita) roda na máquina de
desenvolvimento pelo Tailscale, sem depender da LocalDevVPN ligada no iPhone.
É o mesmo fluxo que o dono já usa com o WingDrive: `.ipa` sem assinatura na
release, `sidestore-source.json` como fonte da SideStore e o reassinador
local (`ios-sideload` + `ios-refresh`, fora deste repositório) que encontra o
iPhone por USB ou pela rede com o registro de pareamento do usbmuxd.

O PWA no Safari ([HUB-00](../hub/HUB-00-hub-pwa-platforms.md)) continua
existindo. O app nativo resolve o que o PWA não resolve: player AVFoundation
sem as limitações do Safari (autoplay, [HUB-08](../hub/HUB-08-ios-autoplay-tap.md)),
Picture in Picture e AirPlay de verdade, catálogo offline e foco no controle
do Apple TV no futuro.

## Passos de implementação

- [ ] [IOS-01](IOS-01-stack-decision.md): Decidir a stack do app iOS e o reaproveitamento do código Android
- [ ] [IOS-02](IOS-02-minimal-client.md): Cliente mínimo: pareamento, índice único, player e favoritos
- [ ] [IOS-03](IOS-03-unsigned-ipa-ci.md): `.ipa` sem assinatura no CI e fonte da SideStore na release
- [ ] [IOS-04](IOS-04-sideload-resign-tailscale.md): Instalação pela SideStore/iLoader e reassinatura pelo Tailscale
- [ ] [IOS-05](IOS-05-device-validation.md): Validação no iPhone físico e ciclo completo de reassinatura

## Critérios de aceite

- [ ] Todas as filhas `Done`.
- [ ] O app instalado por sideload abre um canal ao vivo e um VOD do catálogo publicado.
- [ ] O app continua abrindo depois de dois ciclos de 7 dias sem o dono plugar o cabo nem ligar a LocalDevVPN.
- [ ] Nenhum certificado, Apple ID, senha, UDID, endereço do tailnet ou registro de pareamento no Git.

## Notas

- Restrições da Apple ID gratuita: assinatura vale 7 dias; no máximo 3 apps
  sideloaded ativos ao mesmo tempo, **contando a própria SideStore**; no
  máximo 10 App IDs novos a cada 7 dias. Com SideStore e WingDrive já
  instalados, o StreamWorks ocupa a última vaga. Extensões (widget, Share
  Extension) contam como App ID e ocupam vaga: o app não deve ter extensão.
- Sem conta paga não há push notification remoto, iCloud, App Groups com
  outros apps nem TestFlight.
- O reassinador fica em outro repositório do dono; este repositório só
  versiona o build, a fonte da SideStore e a documentação do fluxo.
