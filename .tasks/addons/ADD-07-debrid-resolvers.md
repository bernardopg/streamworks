---
id: ADD-07
title: "Resolvedores debrid para `infoHash`"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S11
tags: [addons, torrent, secrets]
related_tasks: [ADD-03, CFG-03]
last_updated: 2026-12-29
---
## Descrição

Com uma conta debrid do usuário, um `infoHash` vira link HTTPS comum, sem P2P no servidor nem no aparelho.

## Passos de implementação

- [x] Interface `Resolver` no servidor: `available(hashes)`, `resolve(hash, fileIdx)`.
- [x] Implementações: Real-Debrid, AllDebrid, Premiumize e TorBox, cada uma atrás de um cliente com prazo e limite de taxa.
- [x] Chaves guardadas como segredo (CFG-03): definido/ausente na UI, trocar e revogar.
- [x] `POST /api/addons/resolve`; selo "em cache" nos streams que o debrid entrega na hora.
- [x] Testes com servidores sintéticos de cada API; nenhuma chave real em teste ou fixture.

## Critérios de aceite

- [ ] Stream `infoHash` em cache no debrid toca no Hub e na TV como HTTP.
- [x] Chave inválida ou conta expirada vira mensagem clara, sem expor a chave.
- [x] Nenhuma chave em log, API, HTML ou diagnóstico exportado.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

- 28/12/2026: servidor e Hub prontos (`src/addon_debrid.py`, `DebridPanel.tsx`),
  com a decisão de ordem entre debrid e motor de torrent em
  [addons.md](../../docs/architecture/addons.md), "Resolvedores debrid". Prova:
  `tests/test_addon_debrid.py` (quatro APIs sintéticas, vazamento de chave em
  resposta, log, disco e diagnóstico) e `apps/hub/e2e/debrid.spec.ts`.
- Falta para fechar: conferir cada serviço com uma conta de
  verdade. A lista do que conferir está na mesma página, em "Não provado contra
  o serviço real".
- 2026-12-29: Resolução cancelável no celular e na TV, selo só com cache confirmado e nova resolução ao retomar. Falta validar a reprodução em aparelho com conta real.
