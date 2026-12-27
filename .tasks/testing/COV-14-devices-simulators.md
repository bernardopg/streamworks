---
id: COV-14
title: "Dispositivos e simuladores: PWA no iOS, Android e Electron empacotado"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M3
sprint: S12
tags: [testing, devices, ios, android, electron]
related_tasks: [COV-10, COV-12]
last_updated: 2026-12-09
---
## Descrição

Teste em JVM, jsdom ou Chromium headless não prova o app no aparelho. Validar
os fluxos principais no PWA pelo Safari do iOS Simulator, no app Android em
emulador e em aparelho físico, e no Electron empacotado (AppImage/deb), com
gravação e medição de quadros.

## Passos de implementação

- [x] Roteiro de fluxos (abrir, catálogo, busca, player ao vivo, VOD, voltar, rotação, segundo plano) versionado em `docs/`. Em [device-flows.md](../../docs/platforms/device-flows.md).
- [ ] PWA no Safari do iOS Simulator: instalação na tela inicial, playback HLS nativo, retomada após segundo plano.
- [ ] App Android no emulador e em aparelho: playback, rede caindo e voltando, troca de orientação, controle remoto do Hub.
- [x] Electron empacotado no Linux: primeiro uso, backend embutido, atualização de catálogo, playback com fallback. `apps/hub/e2e/packagedElectron.spec.ts` roda no `hub-e2e` com o pacote do `npm run package:linux:dir` e pasta pessoal vazia. Dois defeitos em [BUGS.md](BUGS.md).
- [ ] Gravar cada fluxo e conferir 60 fps sem quadros perdidos nas telas de lista e no player.
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [ ] Cada plataforma tem gravação e resultado do roteiro anexados ao PR ou à tarefa.
- [ ] Diferença de comportamento entre plataformas registrada como bug ou como limite conhecido.
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.
