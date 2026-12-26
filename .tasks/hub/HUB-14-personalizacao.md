---
id: HUB-14
title: "Preferências e recomendações do perfil"
status: Done
assignee: bernardopg
parent: HUB-00
priority: Medium
milestone: M7
sprint: S02
tags: [hub, pwa, ux]
related_tasks: [HUB-13]
last_updated: 2026-12-26
---
## Descrição

Preferências e recomendações do perfil no desktop e na PWA, preservando a biblioteca e a reprodução.

## Passos de implementação

- [x] Reordenar, ocultar, fixar categorias e restaurar padrões.
- [x] Selecionar página inicial e atalhos inferiores, sincronizar com o perfil.
- [x] Recomendar conteúdo a partir do histórico e validar desktop, tablet e Safari.

## Critérios de aceite

- [x] Validar os fluxos com dados isolados e testes de regressão.
- [x] Conferir a navegação em tela estreita e larga.
- [x] Integrar no main com CI ok. PR #221, publicada na 1.26.0.

## Notas

A validação do dispositivo físico permanece separada da simulação.

### Validação local de 2026-12-20

Perfil → Personalizar navegação permite mover itens no grupo, escolher
quatro atalhos e manter Menu acessível. As configurações da barra e da
biblioteca acompanham o documento de preferências do servidor, com a mesma
regra de última atualização. Sem sincronização, o navegador mantém o estado
local. O dispositivo conserva sua seleção de playlists.

No Chromium com backend local, a seleção de Rádio, a inicial Minha lista,
a recarga e a restauração foram verificadas com GET e POST bem-sucedidos.
O E2E de Perfil repete a navegação em tela estreita. O teste de MP4 do
realBackend.spec.ts salva o título em um contexto, confere a referência sem
URL no servidor e reproduz o filme em outro contexto sem armazenamento prévio.
HubPanel testa a
recomendação por histórico mesmo com a categoria renomeada.

Hub com 803 testes unitários e 32 testes Playwright aprovados. Integração
pendente do CI e do merge. O S02 já excede o limite de trabalho em andamento.

Suíte Python de 2026-12-20 com 4.127 testes aprovados e cobertura de
99,39% incluindo ramificações. Ruff e mypy aprovados.
