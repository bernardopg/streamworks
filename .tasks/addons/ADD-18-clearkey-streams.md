---
id: ADD-18
title: "Streams DASH com ClearKey no contrato e nos players"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S06
tags: [addons, player]
related_tasks: [ADD-06, ADD-15]
last_updated: 2026-12-12
---
## Descrição

O contrato de streams leva URL e cabeçalhos, mas não a chave de um fluxo DASH protegido por ClearKey. A lista do Saimo tem 15 fontes assim (`chave: KID:CHAVE`) e listas M3U trazem o mesmo em `#KODIPROP:inputstream.adaptive.license_key`. Hoje essas fontes são descartadas na leitura (ADD-15).

## Passos de implementação

- [ ] Contrato: campo opcional de ClearKey no stream (`behaviorHints`), validado (hexadecimal, tamanho de KID e chave) e documentado em `docs/architecture/addons.md`.
- [ ] Leitura: `chave:` do Saimo e `#KODIPROP` de licença `clearkey` nas listas M3U preenchem o campo.
- [ ] Hub: tocar DASH com ClearKey (EME `org.w3.clearkey`); Android: Media3 com `LocalMediaDrmCallback`.
- [ ] Fonte com DRM que o aparelho não toca fica fora da escolha automática, com aviso no seletor.

## Critérios de aceite

- [ ] Fluxo DASH sintético com ClearKey toca no Hub e no Android.
- [ ] Chave malformada é recusada na leitura, sem derrubar o resto da lista.
- [ ] A chave não aparece em log.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Só ClearKey, que é chave publicada junto do fluxo. Widevine e PlayReady com servidor de licença ficam fora.
