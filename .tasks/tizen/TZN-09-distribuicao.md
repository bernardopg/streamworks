---
id: TZN-09
title: "Publicar o módulo TizenBrew e validar o ciclo de atualização"
status: To Do
assignee: bernardopg
parent: TZN-00
priority: Medium
milestone: M12
sprint: S14
tags: [tizen, tv]
related_tasks: [TZN-05, TZN-06]
last_updated: 2026-12-30
---
## Descrição

Preparar a entrega pelo gerenciador de módulos e manter o widget pessoal como alternativa. Tratar uma eventual submissão à loja separadamente.

## Passos de implementação

- [x] Incluir o módulo e o widget no fluxo de release e no guia de downloads, sem publicação automática no npm.
- [x] Gerar tarball com manifesto na raiz, ícones e licença do hls.js.
- [x] Conferir o pacote em dry-run, sem publicar.
- [ ] Confirmar titularidade do escopo e autorização para publicar a versão aprovada.
- [ ] Conferir o manifesto publicado e abrir pelo gerenciador de módulos.
- [ ] Testar atualização, reversão e remoção nas duas formas de instalação.

## Critérios de aceite

- [ ] Instalação limpa do módulo pelo nome publicado na Q80AA.
- [ ] Registrar versão instalada e comportamento dos dados no upgrade.

## Notas

2026-12-30. O pacote está preparado localmente. Não há versão publicada por esta tarefa. Para uma distribuição na loja, abrir outra tarefa com direitos, privacidade, materiais, Seller Office e certificação.
