---
id: COV-12
title: "E2E do app completo contra o backend real (web e Electron)"
status: In Progress
assignee: bernardopg
parent: COV-00
priority: High
milestone: M3
sprint: S12
tags: [testing, e2e, playwright, hub, control-room]
related_tasks: [COV-05, COV-07, COV-08]
last_updated: 2026-12-27
---
## Descrição

Os specs do Playwright (`web`, `electron`, `dashboard`, `playbackHeaders`)
usam `apps/hub/e2e/mockBackend.ts`. O mock concorda com o que o Hub espera,
não com o que o servidor faz, então bug de integração passa. Criar uma suíte
E2E que sobe o `control_room_server.py` de verdade com banco e playlists
sintéticos e uma origem HLS local, e percorre os fluxos do usuário.

## Passos de implementação

- [x] Criar fixture de backend real: diretório temporário com SQLite, playlists M3U e EPG sintéticos, servidor em porta efêmera. Feito em `apps/hub/e2e/realBackend.ts`: playlist, configuração, índice de canais e VOD em SQLite (`writeCatalog`, `publishMovie`) e o guia pronto em `consumption.spec.ts`.
- [x] Gerar origem HLS local com `ffmpeg` (segmentos curtos, um canal ao vivo e um VOD) servida por HTTP local. Dois HLS e um MP4, com Range.
- [x] Percorrer no web e no Electron: catálogo, busca, filtros, favoritos, abrir canal, abrir VOD, trocar áudio/legenda, fallback para proxy e transcode. Feito: catálogo, busca, HLS e MP4 no web, HLS no Electron, favoritos entre aparelhos, VOD do Cinema com avanço e retomada (`cinemaSeek.spec.ts`) e transcode de MKV com AC-3; troca de áudio medida pelo tom que sai do player (MKV convertido no web, HLS sem reabrir a fonte e MKV no Electron) e legenda de addon (`tracks.spec.ts`).
- [x] Conferir efeito no servidor (eventos, histórico, status de jobs) e não só a tela. Feito: pedidos na origem, `config/runtime_settings.json`, `config/filters.txt` e `config/blocked_hosts.txt`; eventos de reprodução em `data/playback-stats/` e favoritos (`consumption.spec.ts`); etapa do pipeline disparada pela tela, com o arquivo em disco, e coleta presa cancelada depois de recarregar (`jobs.spec.ts`).
- [x] Coletar V8 coverage do renderer durante o E2E e juntar ao relatório como evidência separada. `tools/coverage/coverage_hub_e2e.sh` e o job "Hub E2E (renderer compilado)" do `coverage.yml`, fora dos pisos. Primeira medição, em 2026-12-27: 65,4% (8.752 de 13.382 linhas) nos 58 testes de navegador.
- [x] Rodar a suíte em job próprio do `ci.yml` (ou do `Coverage`, se for lenta) com vídeo e trace como artifact em falha. Roda no `hub-e2e`, que já publica `test-results/` em falha; o log do servidor vai anexado ao teste.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz. Busca global sem dobra de acento (2026-12-11).

## Critérios de aceite

- [x] Cada fallback de `docs/architecture/playback.md` é exercido contra o servidor real em pelo menos um teste. `playbackFallbacks.spec.ts` (14 testes, web e Electron), `liveRecovery.spec.ts`, `audioVideo.spec.ts` e `cinemaSeek.spec.ts`. O HLS nativo da Apple, o Android e o `mpv` não passam por esse servidor no Playwright e seguem nos testes de cada cliente. Quatro defeitos achados, em [BUGS.md](BUGS.md).
- [x] A suíte roda sem rede externa e sem credencial. Origem local, só arquivos versionados de `config/` e ambiente mínimo no processo do servidor.
- [x] Falha de E2E publica trace, vídeo e log do servidor.
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

### Reprodução local em 2026-12-20

- [x] Gerar 24 s de vídeo sintético com FFmpeg, validar a decodificação integral e testar no player. HLS com TS e fMP4, TS direto, AAC, MP2, DASH, MP4 H.264 e HEVC, HLS HEVC, Matroska AC-3, WebM VP9/Opus, rádio MP3 e redirecionamento HLS para TS.
- [x] Medir no Electron e no Chromium com janela normal e móvel. As 13 entradas avançaram com bytes de áudio e, nos vídeos, quadros. DASH sem CORS registra erro de rede antes do fallback. Com CORS o DASH direto passou. O ensaio de HEVC foi repetido depois de ajustar a seleção do fallback.
- [x] Servir um filme próprio por libtorrent e TorrServer em rede isolada. O agregador recebeu metadados sintéticos de addon. O bilhete abriu um trecho de 8192 bytes e o arquivo de 1624965 bytes, idênticos à origem. O player recebeu o fluxo por um adaptador HTTP local. O teste não instala addons externos.
- [x] Safari no simulador iOS, com leitura do relógio e contadores de quadros. O MP3 silenciado por script terminou cedo inclusive fora do app. Um toque real no cartão da rádio avançou por mais de 27 s sem mudo. O simulador não certifica áudio físico.
- [x] Guardar regressões de áudio e vídeo em `apps/hub/e2e/audioVideo.spec.ts`. Os 34 testes Playwright passaram em rede isolada, assim como 807 testes Vitest, lint, typecheck e build. Uma execução intermediária de SearchOverlay falhou e passou na repetição completa. O build ainda avisa sobre chunks grandes.
- [ ] Validar em aparelhos físicos, transmissões longas e provedores externos autorizados. Não houve ensaio de DRM licenciado, RTSP, RTMP, Cast nem de todas as combinações de codec e origem.

### Ordem de validação após a rodada de 2026-12-20

1. [HUB-15](../hub/HUB-15-avanco-retomada.md) primeiro. Reproduzir avanço e retomada no Cinema, corrigir e manter o caso no Playwright.
2. [ADD-08](../addons/ADD-08-torrent-engine.md) com addon de teste, passando da ficha pelo Control Room até o motor, sem adaptador de teste no caminho. Cobrir Range, parada, troca de fonte e motor indisponível. Conferir o bloqueio de saída sem VPN antes de ensaios externos.
3. [COV-20](COV-20-searchoverlay-flaky.md) para estabilizar a escolha de resultados por teclado antes de integrar as mudanças.
4. [HUB-08](../hub/HUB-08-ios-autoplay-tap.md) e [UX-08](../android/UX-08-player-polish.md) para validar toque, áudio, PiP e retomada em aparelhos físicos. Fazer sessão contínua de 30 minutos com interrupção e reconexão controladas, registrando travamentos e recuperações.

### Verificação de 2026-12-20 após as correções

- [x] Chromium, com o Hub, o Control Room e a origem FFmpeg locais em rede isolada. HLS H.264/AAC, segmentos de 2 s e janela de 10 segmentos. Em 1.800,921 s foram coletadas 1.793 amostras. O relógio, os quadros e os bytes de áudio avançaram em todos os intervalos. Foram 44.957 quadros e 22.156.223 bytes de áudio ao final, sem pausa nem erro no elemento de vídeo.
- [x] A origem passou a responder 503 de 72,261 s a 76,275 s. O proxy respondeu 502 duas vezes e o navegador registrou esses erros. O buffer sustentou a reprodução e o player continuou sem ação manual. Isso não prova reconexão após esgotar o buffer.
- [x] A ficha de addon abriu a mídia via bilhete do Control Room e TorrServer, sem o adaptador anterior. Range e arquivo completo coincidiram com a origem. O desligamento do motor deixou a opção indisponível após o cache de saúde. Ver ADD-08.
- [x] Moto G7 com as 13 entradas, serviço e PiP. Safari no simulador com MKV convertido, avanço e volta. Cinema no Electron e Chromium com arquivo de 30 minutos em rede limitada. Ver UX-08, HUB-08 e HUB-15.
- [x] Passaram 4.135 testes Python com cobertura de 99,39%, 812 testes do Hub e 37 Playwright em loopback. O teste de DASH agora confere a distinção entre ClearKey, DRM e a normalização em caso de falha de rede.

### Verificação final de 2026-12-20

- Safari do iPhone XS físico com vídeo HLS, MKV convertido e rádio MP3.
  A playlist geral passou de ativa para inativa e de volta para ativa por toque.
  A busca exibiu oito escopos. Ver HUB-08 e HUB-12.
- TV física com 1.801 s de avanço e nenhum segundo de travamento medido
  em arquivo local (UX-08). Motor torrent com 1.800 s de leitura conferida
  byte a byte em loopback (ADD-08).
- 4.136 testes Python com 99,39% de cobertura, 812 testes do Hub e
  39 Playwright. O build do Hub separa React e os painéis sob demanda.
  Os testes com o servidor real verificam a carga dos motores locais de
  HLS e DASH e a decodificação de áudio e vídeo.
