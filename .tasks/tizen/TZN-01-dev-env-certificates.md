---
id: TZN-01
title: "Ambiente Tizen, modo desenvolvedor da Q80AA e certificados Samsung"
status: To Do
assignee: bernardopg
parent: TZN-00
priority: Medium
milestone: M12
sprint: S14
tags: [tizen, tv, tooling]
related_tasks: [TZN-02, TZN-05]
last_updated: 2026-12-30
---
## Descrição

Deixar a máquina de desenvolvimento pronta para instalar `.wgt` na Q80AA e
provar a instalação com um app "olá mundo" antes de escrever o app de verdade.

## Passos de implementação

- [ ] Instalar o Tizen Studio (CLI basta) com as extensões **TV Extensions** e **Samsung Certificate Extension** 2.0.73 ou mais nova (as anteriores deixaram de emitir certificado em setembro de 2025). Avaliar rodar tudo num contêiner para não sujar o sistema.
- [ ] Ligar o modo desenvolvedor da TV: Apps, digitar `12345` (botão `123` do controle), ativar, informar o IP da máquina de desenvolvimento e reiniciar a TV segurando o botão liga/desliga.
- [ ] Conectar e ler o DUID: `sdb connect <IP_DA_TV>` e `sdb -s <IP_DA_TV>:26101 shell 0 getduid`.
- [ ] No Certificate Manager, criar perfil do tipo **Samsung** (não Tizen): certificado de autor e certificado de distribuidor com o DUID da Q80AA, entrando com a conta Samsung.
- [ ] Guardar `.p12`, senhas e DUID fora do Git (`~/.config/streamworks/tizen/`), com modelo de variáveis em `tools/tizen_device.env.example`.
- [x] Script `tools/tizen_device.sh` (`connect`, `duid`, `install`, `uninstall`, `logs`), no padrão de `tools/android_device.sh`, com ShellCheck 0.12.
- [ ] Instalar um `.wgt` "olá mundo" com `tizen install` e abrir na TV.
- [ ] Desligar a TV da tomada, religar e conferir se o app continua instalado.

## Critérios de aceite

- [ ] `tools/tizen_device.sh install <wgt>` instala e abre o app de teste na Q80AA.
- [ ] Persistência depois de desligar da tomada verificada e registrada nas notas.
- [x] Nenhum segredo nem identificador da TV versionado; ShellCheck verde.

## Notas

- Instalar com `tizen install -n <arquivo>.wgt -t <alvo>`. O `sdb install`
  copia o pacote mas não registra o app no launcher.
- O certificado de distribuidor só vale para os DUIDs listados nele; outra TV
  exige novo certificado. Trocar de certificado exige desinstalar o app antes.
- O modo desenvolvedor aceita conexão `sdb` só do IP configurado na TV.
- O FAQ da Samsung diz que app instalado pelo Tizen Studio sai quando a TV
  é desligada ou desconectada. Relatos de quem instala o Jellyfin em
  modelos 2021+ dizem que o app fica; por isso o passo de verificação.
- Alternativa sem GUI para gerar certificados: projetos da comunidade que
  chamam o serviço de certificados da Samsung (ex.: `tizencertificates`).

2026-12-30. CLI 2.5.25, SDB 4.2.36 e esquemas Samsung TV 6.0 conferidos em Linux. O gerenciador de certificados abriu em sessão gráfica isolada. Extensão 2.0.75 preparada para o aceite do usuário. Faltam login, perfil Samsung, DUID e aparelho. A CLI retornou zero com perfil inexistente e pacote sem assinaturas. O teste do instalador exige recusa antes do SDB.
