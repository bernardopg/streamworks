---
id: ADD-04
title: "Hub e PWA: tela de Addons, fileiras e ficha com streams"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
tags: [addons, hub]
related_tasks: [ADD-03]
last_updated: 2026-12-06
---
## Descrição

A mesma UI do desktop e do navegador ganha a gestão de addons e passa a mostrar o que eles entregam.

## Passos de implementação

- [ ] Configurações → Addons: instalar por URL, lista com estado e saúde, ordenar, habilitar, remover, liberar adulto.
- [ ] Aviso de responsabilidade e de privacidade na instalação; selo `P2P` quando o manifesto declarar.
- [ ] Fileiras de catálogo dos addons no Cinema, com busca quando o catálogo declarar `search`.
- [ ] Ficha: lista de streams agrupada por addon, com qualidade, tamanho e o texto do addon como texto puro.
- [ ] `/configure` abre no navegador do sistema; a URL final volta por colar ou pelo esquema `streamworks://addon`.

## Critérios de aceite

- [ ] Instalar um addon sintético, abrir um título e tocar um stream `url` no Electron e no PWA.
- [ ] `npm run lint`, `typecheck`, `test:coverage` e `build` verdes, com os limites do `vitest.config.ts`.
- [ ] Texto de addon com HTML aparece literal, sem ser interpretado.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
