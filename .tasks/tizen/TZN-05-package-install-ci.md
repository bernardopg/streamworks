---
id: TZN-05
title: "Empacotamento `.wgt`, instalação por script e build no CI"
status: In Progress
assignee: bernardopg
parent: TZN-00
priority: Medium
milestone: M12
sprint: S14
tags: [tizen, tv, ci, release, distribution]
related_tasks: [TZN-01, TZN-02]
last_updated: 2026-12-30
---
## Descrição

Transformar o app em pacote reproduzível: o CI monta o conteúdo do `.wgt`
sem assinatura e a máquina de desenvolvimento assina com o certificado
Samsung local e instala na TV com um comando.

## Passos de implementação

- [x] `apps/tizen/` com `config.xml` (id do pacote, `tizen:profile name="tv-samsung"`, privilégios mínimos, ícones 512 e 117 px).
- [x] Configurar o CI para gerar e testar o widget e o módulo sem certificados Samsung.
- [x] `tools/tizen_device.sh package` roda `tizen package -t wgt -s <perfil>` com o certificado local; `install` roda `tizen install -n <arquivo>.wgt -s <serial>`.
- [ ] Se a decisão da TZN-02 for TizenBrew, publicar o módulo e documentar como adicioná-lo na TizenBrew.
- [x] Documentar em `docs/platforms/samsung-tizen.md`: modo desenvolvedor, certificados, instalação, atualização e desinstalação.

## Critérios de aceite

- [ ] Do zero, um comando monta, assina e instala o app na Q80AA.
- [ ] O CI produz o artefato sem acesso a certificado.
- [ ] ShellCheck, gates do `.github/` e os testes do app verdes.

## Notas

- Pacote assinado com outro certificado não substitui o instalado: é
  preciso desinstalar antes.

2026-12-30. Build local de @bernardopg/streamworks-tv 0.1.0 e conteúdo do widget. XSD oficial do Tizen 6.0 e npm publish --dry-run conferidos. O grupo `demais` entrega `streamworks-tizen`. O contrato local de `release-manifest` confere a inclusão dos dois arquivos, rejeita o ZIP ausente e verifica a configuração de assinatura e proveniência. Execução hospedada e validação na TV pendentes.
