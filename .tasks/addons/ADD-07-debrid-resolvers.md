---
id: ADD-07
title: "Resolvedores debrid para `infoHash`"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S11
tags: [addons, torrent, secrets]
related_tasks: [ADD-03, CFG-03]
last_updated: 2026-12-09
---
## Descrição

Com uma conta debrid do usuário, um `infoHash` vira link HTTPS comum, sem P2P no servidor nem no aparelho.

## Passos de implementação

- [ ] Interface `Resolver` no servidor: `available(hashes)`, `resolve(hash, fileIdx)`.
- [ ] Implementações: Real-Debrid, AllDebrid, Premiumize e TorBox, cada uma atrás de um cliente com prazo e limite de taxa.
- [ ] Chaves guardadas como segredo (CFG-03): definido/ausente na UI, trocar e revogar.
- [ ] `POST /api/addons/resolve`; selo "em cache" nos streams que o debrid entrega na hora.
- [ ] Testes com servidores sintéticos de cada API; nenhuma chave real em teste ou fixture.

## Critérios de aceite

- [ ] Stream `infoHash` em cache no debrid toca no Hub e na TV como HTTP.
- [ ] Chave inválida ou conta expirada vira mensagem clara, sem expor a chave.
- [ ] Nenhuma chave em log, API, HTML ou diagnóstico exportado.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
