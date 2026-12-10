---
id: IOS-03
title: "`.ipa` sem assinatura no CI e fonte da SideStore na release"
status: To Do
assignee: bernardopg
parent: IOS-00
priority: Medium
milestone: M11
sprint: S13
tags: [ios, ci, release, distribution]
related_tasks: [IOS-02, IOS-04]
last_updated: 2026-12-10
---
## Descrição

O GitHub Actions gera o `.ipa` sem assinatura em runner macOS e a release
publica o arquivo junto com um `sidestore-source.json`. A SideStore lê a
fonte em `releases/latest/download/sidestore-source.json` e oferece a
atualização no aparelho. Mesmo desenho do WingDrive, adaptado aos gates deste
repositório.

## Passos de implementação

- [ ] Workflow `.github/workflows/ios.yml`: `xcodebuild archive -destination 'generic/platform=iOS' CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY=""`, `Payload/` zipado em `StreamWorks-<versão>-ios-unsigned.ipa`.
- [ ] Actions pinadas por SHA, `persist-credentials: false`, job incluído no `ci-ok` (só quando `apps/ios/**` muda, para não gastar minuto de macOS em todo PR).
- [ ] Gerador da fonte da SideStore em `tools/release/` (nome, bundle id, versão, data, URL de download, tamanho, `minOSVersion`), com teste em `tests/`.
- [ ] Release anexa o `.ipa` e o `sidestore-source.json`; `tools/check_release_metadata.py` passa a conferir a versão do app iOS.
- [ ] Documentar em `docs/ci-cd-release.md`.

## Critérios de aceite

- [ ] Um PR que toca `apps/ios/` produz o `.ipa` como artefato; um PR que não toca não roda o job macOS.
- [ ] A release de teste tem `.ipa` e `sidestore-source.json` válidos; a SideStore adiciona a fonte e lista o app.
- [ ] `yamllint`, `actionlint`, `zizmor` e `pytest tests/test_ci_workflows.py` verdes.

## Notas

- Repositório público: runner macOS hospedado é gratuito, mas lento; manter
  cache do DerivedData e do SwiftPM.
- O `.ipa` sem assinatura não instala sozinho: quem assina é a SideStore no
  aparelho ou o reassinador local (IOS-04).
