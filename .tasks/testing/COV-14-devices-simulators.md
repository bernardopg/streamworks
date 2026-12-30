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
last_updated: 2026-12-29
---
## Descrição

Teste em JVM, jsdom ou Chromium headless não prova o app no aparelho. Validar
os fluxos principais no PWA pelo Safari do iOS Simulator, no app Android em
emulador e em aparelho físico, e no Electron empacotado (AppImage/deb), com
gravação e medição de quadros.

## Passos de implementação

- [x] Roteiro de fluxos (abrir, catálogo, busca, player ao vivo, VOD, voltar, rotação, segundo plano) versionado em `docs/`. Em [device-flows.md](../../docs/platforms/device-flows.md).
- [x] PWA no Safari do iOS Simulator: instalação na tela inicial, playback HLS nativo, retomada após segundo plano. Em [web-ios.md](../../docs/platforms/web-ios.md).
- [ ] App Android no emulador e em aparelho: playback, rede caindo e voltando, troca de orientação, controle remoto do Hub.
- [x] Electron empacotado no Linux: primeiro uso, backend embutido, atualização de catálogo, playback com fallback. `apps/hub/e2e/packagedElectron.spec.ts` roda no `hub-e2e` com o pacote do `npm run package:linux:dir` e pasta pessoal vazia. Segundo plano incluído. Quatro defeitos corrigidos e um aberto em [BUGS.md](BUGS.md).
- [ ] Gravar cada fluxo e conferir 60 fps sem quadros perdidos nas telas de lista e no player.
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [ ] Cada plataforma tem gravação e resultado do roteiro anexados ao PR ou à tarefa.
- [ ] Diferença de comportamento entre plataformas registrada como bug ou como limite conhecido.
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.

## Notas

- 2026-12-29, Electron empacotado no Linux, segundo plano (fluxo 8): minimizar e
  esconder na bandeja, 12 s fora em cada saída, com e sem som. Comando, em
  `apps/hub`, com o pacote de `npm run package:linux:dir`:
  `STREAMWORKS_HUB_PACKAGE=dist/linux-unpacked npx playwright test
  e2e/packagedElectron.spec.ts --trace off`. No SHA `9fc643a`, três passadas
  seguidas com 10 de 10 e exit 0. As medidas estão em
  [device-flows.md](../../docs/platforms/device-flows.md).
  Achou dois defeitos, corrigidos: o canal convertido e mudo que somava atraso e a
  janela escondida que voltava sozinha. Cada um reprova com o pacote sem a
  correção. Os outros testes reprovam com a retomada quebrada de propósito: canal
  7,2 s mais atrás, filme 5 s antes. Um terceiro defeito, a queda do canal
  convertido, ficou aberto ([BUGS.md](BUGS.md)). Falta conferir num ambiente de
  trabalho real, com bandeja, som e placa de vídeo.
- 2026-12-29, PWA instalada na Tela de Início do simulador de iOS: instalação,
  filme, segundo plano e retomada conferidos
  ([web-ios.md](../../docs/platforms/web-ios.md)). A abertura mostra uma tela
  branca do iOS antes do primeiro desenho da página; medir num iPhone físico
  antes de decidir se vale criar imagens de abertura.
- 2026-12-27, PWA no Safari do simulador de iOS: voltar e segundo plano ao vivo
  conferidos ([web-ios.md](../../docs/platforms/web-ios.md)). Faltam a instalação
  na tela inicial e o filme em segundo plano.
- 2026-12-27, Android no emulador (API 37, 1.27.1 de debug, catálogo e mídia
  sintéticos): abrir, ao vivo, filme, voltar, rotação, segundo plano e queda de
  rede passaram sem defeito ([android.md](../../docs/platforms/android.md)).
  O catálogo e a busca acharam dois defeitos, corrigidos ([BUGS.md](BUGS.md)).
  Faltam o controle remoto do Hub e a passada em aparelho físico, onde se mede a
  fluidez.
- 2026-12-27, Electron empacotado no Linux: busca, filme (avançar, voltar e
  retomar depois de reabrir o app) e voltar passaram a rodar em
  `packagedElectron.spec.ts`. O teste achou um defeito, corrigido
  ([BUGS.md](BUGS.md)).
