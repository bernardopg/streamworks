---
id: ADD-04
title: "Hub e PWA: tela de Addons, fileiras e ficha com streams"
status: Done
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
tags: [addons, hub]
related_tasks: [ADD-03]
last_updated: 2026-12-07
---
## Descrição

A mesma UI do desktop e do navegador ganha a gestão de addons e passa a mostrar o que eles entregam.

## Passos de implementação

- [x] Configurações → Addons: instalar por URL, lista com estado e saúde, ordenar, habilitar, remover, liberar adulto. — `AddonsPanel.tsx`.
- [x] Aviso de responsabilidade e de privacidade na instalação; selo `P2P` quando o manifesto declarar.
- [x] Fileiras de catálogo dos addons no Cinema, com busca quando o catálogo declarar `search`. — `AddonShelf.tsx`.
- [x] Ficha: lista de streams agrupada por addon, com qualidade, tamanho e o texto do addon como texto puro.
- [x] `/configure` abre no navegador do sistema; a URL final volta por colar ou pelo esquema `streamworks://addon`. — manifesto com `configurationRequired` não instala e devolve `configure_url`; `POST /api/addons/configure` traz a página de um addon instalado; Electron registra `streamworks://addon` (`src/main/addonLink.ts`); PWA aceita `#/install-addon/<url>`.

## Critérios de aceite

- [x] Instalar um addon sintético, abrir um título e tocar um stream `url` no Electron e no PWA. — PWA com o addon de exemplo (1280×720). Electron em 2026-12-08: addon sintético com `configurationRequired`, página aberta pelo `xdg-open`, link `streamworks://addon` entregue por segunda instância, instalado, ficha aberta e vídeo 1280×720 tocando.
- [x] `npm run lint`, `typecheck`, `test:coverage` e `build` verdes, com os limites do `vitest.config.ts`. — 492 testes.
- [x] Texto de addon com HTML aparece literal, sem ser interpretado. — `AddonShelf.test.tsx` e `AddonsPanel.test.tsx`.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-07: falta abrir `/configure` no navegador do sistema, o esquema
`streamworks://addon` e a conferência na janela do Electron.

2026-12-08: `/configure`, link `streamworks://addon` (Electron, pelo pacote)
e `#/install-addon/<url>` (PWA); o link só preenche o campo, sem instalar.
Conferido na janela do Electron com addon sintético.
