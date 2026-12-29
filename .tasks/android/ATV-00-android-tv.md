---
id: ATV-00
title: "Épico: Android 7+ e Android TV com controle remoto"
status: In Progress
assignee: bernardopg
priority: High
milestone: M4
sprint: S02
tags: [epic, android, tv]
related_tasks: [ATV-01, ATV-12]
last_updated: 2026-12-13
---
## Descrição

Um único APK que instala do Android 7.0 (API 24) ao 17, é operável só com o
controle remoto em Android TV, Google TV, Fire TV e caixas genéricas, e fica
fluido numa caixa de 1 GB com GPU só GLES 2.0, sem mudar a experiência do
celular. Desenho, medições e ordem no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [x] [ATV-01](ATV-01-api24-compat.md): Compatibilidade com Android 7.0 (minSdk 24): build, lint e instalação
- [ ] [ATV-02](ATV-02-emulator-ci-gate.md): Emulador Android TV API 24 e gate de CI para o piso de compatibilidade
- [x] [ATV-03](ATV-03-tv-mode-focus.md): Modo TV e destaque de foco visível em todas as telas
- [x] [ATV-04](ATV-04-detail-sheet-focus.md): Ficha do canal e overlays operáveis só com o D-pad
- [ ] [ATV-05](ATV-05-tv-home.md): Tela inicial 10-foot: trilho de navegação, herói e fileiras
- [x] [ATV-06](ATV-06-tv-player-remote.md): Player com controle remoto: zapping, busca, ajustes e teclas de mídia
- [x] [ATV-07](ATV-07-sync-timeout.md): Sincronização com prazo: sem spinner eterno quando o servidor não responde
- [x] [ATV-08](ATV-08-weak-hw-playback.md): Reprodução em hardware fraco: decodificador, resolução e buffers
- [ ] [ATV-09](ATV-09-perf-memory-1gb.md): Fluidez e memória em 1 GB: Baseline Profile, recomposição e imagens
- [x] [ATV-10](ATV-10-tls-android7.md): HTTPS do servidor no Android 7.x: raízes Let's Encrypt embarcadas
- [ ] [ATV-11](ATV-11-search-settings-dpad.md): Busca, conexão com o servidor e configurações com o D-pad
- [ ] [ATV-12](ATV-12-distribution-android7.md): Distribuição para Android 7+ e TV: release, docs e site
- [x] [ATV-13](ATV-13-box-bench-harness.md): Bancada da caixa: trava de aparelho, benchmark repetível e relatório antes/depois
- [x] [ATV-14](ATV-14-country-scope-catalog.md): Catálogo com escopo de país no modo conectado (Brasil primeiro)
- [x] [ATV-15](ATV-15-catalog-cache-hygiene.md): Cache do catálogo no aparelho: poda de chunks e fim do fallback v1 em memória
- [x] [ATV-16](ATV-16-tv-home-defects.md): Defeitos da tela inicial na TV vistos na caixa em 2026-12-13
- [ ] [ATV-17](ATV-17-hub-parity-live-home.md): Paridade com o Hub: "No ar agora" e início com favoritos e recentes
- [ ] [ATV-18](ATV-18-state-based-textfield.md): Campos de texto no BasicTextField com TextFieldState
- [x] [ATV-19](ATV-19-tv-search-focus.md): Busca na TV: foco vai para os resultados e teclado físico digita
- [x] [ATV-20](ATV-20-connections-copy-focus.md): Conexões: foco visível nos botões e textos sem termo técnico
- [x] [ATV-21](ATV-21-refresh-feedback-active-chip.md): Atualizar dá retorno e o chip da categoria ativa fica visível
- [x] [ATV-22](ATV-22-standalone-catalog-build.md): Montagem do catálogo no aparelho em segundos, não em meia hora
- [x] [ATV-23](ATV-23-series-page-art-episodes.md): Página da série com capa e nome dos episódios
- [x] [ATV-24](ATV-24-release-visual-check.md): Inspeção visual da candidata à 1.28.0 na TV
- [x] [ATV-25](ATV-25-debug-build-codec-crash.md): App de depuração fecha num canal que a versão de publicação toca
- [x] [ATV-26](ATV-26-row-offset-after-reorder.md): fileira do Ao vivo reabre deslocada quando a ordem dos canais muda

## Critérios de aceite

- [ ] Todas as filhas `Done`, com evidência no emulador API 24 TV e na caixa de referência.
- [ ] Do boot ao canal tocando só com o controle, em Android 7.x e em Android TV atual.
- [ ] Metas de fluidez e memória de ATV-09 atingidas em release.
