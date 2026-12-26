---
id: HUB-00
title: "Épico: Hub e PWA, pendências de plataforma e distribuição"
status: To Do
assignee: bernardopg
priority: Medium
milestone: M7
sprint: S02
tags: [epic, hub, pwa, distribution]
related_tasks: [HUB-03]
last_updated: 2026-12-20
---
## Descrição

Fechar o que ficou aberto no Hub desktop e no PWA: o ao vivo no Safari, a
validação no iPhone e iPad, um bug do player ao vivo no desktop e a
distribuição (atualização automática, Flatpak, outras plataformas,
TypeScript 7).

## Passos de implementação

- [ ] [HUB-01](HUB-01-safari-live-cold-start.md): Partida a frio do ao vivo no Safari: probe, primeiro segmento e retry
- [ ] [HUB-02](HUB-02-ios-manual-validation.md): Validação manual do PWA no iPhone e iPad
- [x] [HUB-03](HUB-03-live-validating-origin.md): Player ao vivo do Hub parado em "Validando origem"
- [x] [HUB-04](HUB-04-auto-update.md): Atualização automática do Hub desktop (electron-updater)
- [ ] [HUB-05](HUB-05-flatpak.md): Publicar o Hub em Flatpak/Flathub
- [ ] [HUB-06](HUB-06-windows-macos.md): Avaliar Hub para Windows e macOS
- [x] [HUB-07](HUB-07-typescript-7.md): TypeScript 7 e remedição da toolchain do Hub
- [x] [HUB-08](HUB-08-ios-autoplay-tap.md): Toque extra para tocar no Safari do iPhone
- [x] [HUB-09](HUB-09-friendly-source-labels.md): Rótulo de fonte amigável no seletor de fontes
- [ ] [HUB-10](HUB-10-pwa-touch-ui.md): PWA no toque: player em pé, gestos, busca e navegação no celular e no tablet
- [x] [HUB-11](HUB-11-navegacao.md) Navegação adaptativa e administração
- [x] [HUB-12](HUB-12-explorar.md) Explorar canais, programação e fontes
- [x] [HUB-13](HUB-13-biblioteca.md) Biblioteca e descoberta no Cinema
- [x] [HUB-14](HUB-14-personalizacao.md) Preferências e recomendações do perfil
- [ ] [HUB-15](HUB-15-avanco-retomada.md) Avanço e retomada em filmes convertidos

## Critérios de aceite

- [ ] Todas as filhas `Done` ou descartadas com decisão registrada.
