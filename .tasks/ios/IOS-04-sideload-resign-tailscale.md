---
id: IOS-04
title: "Instalação pela SideStore/iLoader e reassinatura pelo Tailscale"
status: To Do
assignee: bernardopg
parent: IOS-00
priority: Medium
milestone: M11
sprint: S13
tags: [ios, distribution, operations]
related_tasks: [IOS-03, IOS-05]
last_updated: 2026-12-10
---
## Descrição

Instalar o `.ipa` da release no iPhone e mantê-lo assinado sem ação manual.
A primeira instalação usa o iLoader (ou a própria SideStore com a fonte da
IOS-03). A reassinatura roda na máquina de desenvolvimento pelo reassinador
que o dono já usa com o WingDrive: ele reaproveita a conta e o estado de
anisette do iLoader, encontra o iPhone por USB ou pelo Tailscale com o
registro de pareamento do usbmuxd e reassina quando a assinatura passa de 4
dias. Assim a LocalDevVPN da SideStore deixa de ser necessária para renovar.

## Passos de implementação

- [ ] Primeira instalação do `.ipa` pelo iLoader; registrar o bundle id final (a SideStore e o iLoader acrescentam o sufixo do time).
- [ ] Acrescentar o StreamWorks à lista de apps do reassinador local (fora deste repositório), com download do `.ipa` da última release.
- [ ] Confirmar que o timer de reassinatura renova o StreamWorks pela rede do Tailscale com o iPhone fora do USB.
- [ ] Documentar o fluxo em `docs/platforms/ios-native.md`: instalação, fonte da SideStore, reassinatura, limites da Apple ID gratuita e o que fazer quando a assinatura vence.
- [ ] Documentar a recuperação: app vencido abre com erro de "não pode ser verificado"; reassinar resolve sem perder os dados do app.

## Critérios de aceite

- [ ] Reassinatura automática pelo Tailscale registrada no log do reassinador, com o iPhone longe do computador.
- [ ] O app mantém token e favoritos depois da reassinatura.
- [ ] Documento sem Apple ID, senha, UDID, nome de máquina ou endereço do tailnet.

## Notas

- Com SideStore, WingDrive e StreamWorks, a conta gratuita fica no limite de
  3 apps ativos. Um quarto app exige desativar um deles na SideStore.
- Reinstalar com outro bundle id gasta um dos 10 App IDs da semana; não
  trocar o bundle id entre releases.
