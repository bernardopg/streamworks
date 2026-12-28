---
name: streamworks-android-devices
description: Testar, depurar, medir e mostrar o app Android do StreamWorks em aparelho real ou emulador. Celular de teste é o Moto G7 e TV de teste é a caixa MXQ Pro 4K 5G; conexão por USB, depois rede, e só então emulador, um emulador por vez; tela visível no painel de aparelhos do T3 Code. Use antes de instalar, abrir, navegar, capturar, gravar, medir ou depurar o app em qualquer aparelho Android.
---

# Aparelhos Android de teste do StreamWorks

Regra curta em [AGENTS.md](../../../AGENTS.md) ("Aparelhos Android de
teste"). Esta skill é o procedimento completo. Ela funciona sozinha (com
`tools/android_device.sh`) e junto com o painel de aparelhos do T3 Code e a
skill global `simulators`: o dono acompanha a tela pelo painel, de longe.

## 1. Qual aparelho

| Formato | Aparelho de teste | Android | Emulador de reserva |
| --- | --- | --- | --- |
| Celular | Moto G7 (arm64, 4 GB) | 15 (API 35) | AVD `streamworks-api37` (API 37) |
| TV | MXQ Pro 4K 5G (RK3229, 1 GB, Mali-400 só GLES 2.0, 1280×720 a 160 dpi, sem Google Play Services) | 7.1.2 (API 25) | AVD `streamworks-atv-api24` (Android TV API 24, perfil da caixa) |

- Mudança de celular (toque, layout, desempenho): Moto G7.
- Mudança de TV (D-pad, foco, 10-foot, 1 GB): caixa MXQ.
- Piso de compatibilidade (API 24): só o emulador TV tem Android 7.0.
- Mudança que afeta os dois formatos: teste um, desligue, teste o outro.

## 2. Ordem de conexão

1. **ADB por USB** no aparelho físico.
2. **ADB pela rede**, se o USB não estiver acessível.
3. **Emulador**, só se nenhum dos dois responder (ou para o que o físico não
   cobre, como a API 24).

`tools/android_device.sh` aplica essa ordem:

```bash
tools/android_device.sh status          # o que responde agora, e como
tools/android_device.sh resolve phone   # serial escolhido (exit 3: nenhum)
tools/android_device.sh resolve tv --no-emulator
```

Seriais e endereços ficam fora do Git, em
`~/.config/streamworks/android-devices.env` (modelo:
`tools/android_devices.env.example`; `STREAMWORKS_DEVICES_ENV` troca o
caminho). Nunca copie esses valores para arquivo versionado, PR, issue ou
log público. `STREAMWORKS_DEVICE=<serial>` força um aparelho.

## 3. Um emulador por vez

A máquina não aguenta emulador de celular e de TV juntos com builds e
testes. Regras:

- **No máximo um emulador ligado**, de qualquer projeto. Antes de subir,
  `tools/android_device.sh status` (ou `device_list` no T3) deve mostrar
  "emulador ligado: nenhum".
- `tools/android_device.sh emulator up phone|tv` recusa se houver outro
  emulador ligado ou se o aparelho físico do alvo responder (`--force` só
  para o que o físico não cobre, e diga o motivo).
- **Compile antes de ligar o emulador.** Gradle e emulador ao mesmo tempo já
  deixaram o shell do Android sem resposta (comentário no `ci.yml`).
- Emulador aberto pelo dono no painel do T3 é dele: não desligue nem use sem
  ele pedir. `emulator down` só desliga as AVDs do StreamWorks.
- Terminou, desligue: `tools/android_device.sh emulator down`.

## 4. No T3 Code: mostrar a tela ao dono

O painel de aparelhos mostra a tela ao vivo, de aparelho físico (USB ou rede)
ou emulador. Use sempre que o dono puder querer acompanhar.

1. Escolha o serial: `tools/android_device.sh resolve <alvo>`; se precisar de
   emulador, `tools/android_device.sh emulator up <alvo>` (headless; o serial
   sai na última linha, ex.: `emulator-5584`).
2. Carregue as ferramentas (`ToolSearch`
   `select:mcp__t3-code__device_list,mcp__t3-code__device_open,mcp__t3-code__device_screenshot,mcp__t3-code__device_close`).
3. `device_open` com `hostId: "local"` e `deviceId: "<serial>"`. Aparelho
   físico aparece pelo serial USB ou `ip:porta`; emulador ligado aparece
   como `emulator-NNNN`. A resposta traz o caminho do `agent-device` preso
   àquele aparelho: use exatamente esse caminho.
4. Pelo `agent-device`: abrir o app, teclas, toques (só celular), texto,
   capturas e gravações. Primeiro `open com.streamworks.android.debug`
   (debug) ou `open com.streamworks.android` (release).
5. `device_screenshot` só para olhar; prova vai para arquivo com
   `agent-device screenshot <arquivo>` ou `record`.
6. Pelo `adb` (ou pelo script): build, instalação, logs, `dumpsys`,
   `am instrument` e o que o `agent-device` não faz.
7. Ao terminar: `agent-device close`, `device_close` (sem `shutdown`) e,
   se ligou emulador, `tools/android_device.sh emulator down`.

`device_open` de uma AVD desligada também a liga (nas portas do T3, de 5554
em diante); a regra de um emulador por vez continua valendo.

Fora do T3 (Codex, terminal, CI), o mesmo fluxo roda só com o script:
`install`, `open`, `keys`, `shot`, `logs`, `mem`, `gfx`.

### Trava: um dono por aparelho

Cada alvo (`phone`, `tv`, `emulator`) tem uma trava `flock` em
`$XDG_RUNTIME_DIR` (ou `/run/user/<uid>`; nunca em `/tmp`). Quem não a segura
não instala, não abre o app, não manda tecla e não mede. A trava é do apelido
do alvo, não do serial: `tv` vale para a caixa e para o emulador de TV.

```bash
tools/android_device.sh lock-status                 # quem segura cada trava
tools/android_device.sh lock tv -- <comando...>     # roda como dono da caixa
tools/android_device.sh lock tv --wait 600 -- ...   # espera até 10 min pela vez
```

- `install`, `open`, `keys`, `shot`, `mem`, `gfx` e `emulator up|down` entram
  pela trava sozinhos: pegam-na enquanto rodam e recusam com **exit 4**, com
  o pid, o comando e a idade do dono, se outro processo a segura. `resolve`,
  `status` e `logs` só leem e não entram.
- Uma sessão com vários passos (instalar, navegar, capturar) roda inteira
  dentro de `lock <alvo> -- <script>`; os comandos de dentro herdam a trava
  do dono. Ela vale enquanto o comando ou um filho dele estiver vivo, mesmo
  que o processo do `lock` morra.
- O `agent-device` e o `adb` cru não conhecem a trava: **rode-os dentro de
  `lock <alvo> --`**.
- O `lock-status` mostra o pid, o programa e a idade do dono, nunca os
  argumentos dele.
- Recebeu a recusa: espere (`--wait`) ou faça outra etapa. **Não mate o dono
  da trava** nem apague os arquivos dela.

## 5. Celular: Moto G7

É o celular pessoal do dono. Tem os dois builds lado a lado, cada um com
dados e token de aparelho próprios:

| Build | Pacote | Nome na gaveta | Uso |
| --- | --- | --- | --- |
| release publicado | `com.streamworks.android` | StreamWorks | uso diário do dono; medições |
| debug | `com.streamworks.android.debug` | StreamWorks Dev | desenvolvimento e testes instrumentados |

Regras:

- Instale só com `install -r` (`tools/android_device.sh install phone [apk...]`;
  aceita o APK de testes junto, e no Android 7 usa `push` + `pm install`,
  porque o `adb install` em streaming trava lá).
  **Nunca** desinstale, `pm clear` ou rode `connectedDebugAndroidTest`: o
  teardown desinstala o app e apaga favoritos, histórico e servidor salvo.
  Testes instrumentados: instale os dois APKs com `adb install -r -t` e rode
  `am instrument -w com.streamworks.android.debug.test/androidx.test.runner.AndroidJUnitRunner`
  direto. Eles só tocam o debug; o release do dono fica intacto.
- `INSTALL_FAILED_UPDATE_INCOMPATIBLE` (mesmo pacote, outra assinatura: por
  exemplo o debug do CI sobre o debug local): pare e pergunte ao dono antes
  de desinstalar.
- Não abra nem capture outros apps; captura fora do StreamWorks pode mostrar
  dado pessoal e nunca vai para o Git.
- Toque, `fill` e gestos do `agent-device` são permitidos.
- Bateria e recursos: `tools/ci/android_resource_probe.sh` (confira
  `battery_unplugged: true` no JSON antes de confiar no mAh).

## 6. TV: caixa MXQ Pro 4K 5G

Leia o `TESTING.md` do repositório de ferramentas da caixa
(`TV_TOOLS_DIR` na configuração local) antes da primeira sessão. Regras que
valem sempre:

- **Só teclas.** Toque injetado (`input tap`/`swipe`) derruba o
  `system_server` desta ROM. No `agent-device`, use apenas
  `tv-remote press <up|down|left|right|select|back|home|menu|media-play-pause|channel-up|channel-down|info|guide>`
  e `open`. **Nunca** `press @ref`, `press x y`, `click`, `fill`, `scroll`,
  `gesture` ou `longpress` na caixa. Fora do T3:
  `tools/android_device.sh keys tv down ok back`.
- Texto: foque o campo com as teclas e use `agent-device type "<texto>"`
  (não verificado na caixa; se ela reiniciar, registre e use o teclado na
  tela com as setas).
- `snapshot -i` funciona no emulador e marca o item `[focused]`; confira o
  foco com `agent-device is focused '<seletor>'`. Na caixa, passe
  `--timeout 30000`: com animação infinita na tela o dump pode não terminar.
  Sem snapshot, use captura de tela.
- O `adbd` da caixa atende **um cliente TCP por vez**. O adb server desta
  máquina é esse cliente; não conecte de outra máquina ao mesmo tempo. Pelo
  USB a limitação some.
- Vídeo tocando pode sair preto no `screencap`. Para ver a reprodução, use a
  captura HDMI (`scripts/capture.sh start` no repositório da caixa).
- O painel do T3 gasta CPU e memória da caixa (1 GB). **Feche o painel antes
  de medir** desempenho ou memória; medição com painel aberto não vale.
- Depois de instalar um APK para medir, compile AOT como o `box.sh install`:
  `adb shell cmd package compile -m speed -f com.streamworks.android`
  (release; no debug, `com.streamworks.android.debug`).
- **Debug compilado com `-m speed` cai no Android 7.1 da caixa** ao tocar
  MPEG-TS: `IncompatibleClassChangeError` em `Renderer.getDurationToProgressUs`,
  na thread do ExoPlayer (medido em 2026-12-27, 100% das vezes no mesmo canal). O
  release, também em `speed`, toca o mesmo canal sem queda. Para testar
  reprodução na caixa, gere `assembleRelease` num clone com
  `applicationIdSuffix = ".debug"` e assine com a chave de debug. A compilação
  leva 1 minuto, contra 5 do debug.
- Depois de uma queda, o `MediaPlaybackService` volta sozinho com outro PID.
  Processo vivo não prova que o app seguiu aberto: confira `mResumedActivity`.
- Caixa travou: siga "Quando a box trava" no `TESTING.md` (rede cai sozinha
  e volta; ADB por USB funciona mesmo com o boot em loop).

## 7. Emuladores

| AVD | Imagem | Uso | Limite |
| --- | --- | --- | --- |
| `streamworks-api37` | `android-37.0;google_apis;x86_64`, Pixel 6 | celular sem o Moto G7; `targetSdk` | decodificador `c2.goldfish.h264` falha em lives H.264 reais |
| `streamworks-atv-api24` | `android-24;android-tv;x86`, 1280×720, 160 dpi, 1 GB, D-pad | TV sem a caixa; piso API 24 | CPU x86 e SwiftShader não imitam Cortex-A7 + Mali-400 |

- Criar: `tools/android_emulator.sh setup` (celular); TV com os comandos de
  "Como testar" em `docs/platforms/android-tv-plan.md`.
- Emulador prova função, foco e fluxo. **Desempenho, memória e reprodução de
  vídeo só valem no aparelho físico**, em build release.
- A skill global `simulators`/`android-sim` serve a apps Expo (pool de
  Pixels 720×1600). Este app é nativo (Gradle): use esta skill. O painel do
  T3 é o mesmo.

## 8. Ciclo de teste

```bash
# 1. build (JDK 26+; o 17 padrão falha)
cd apps/android
JAVA_HOME=/usr/lib/jvm/java-27-openjdk ./gradlew assembleDebug --no-daemon
cd ../..
# 2. aparelho (USB > rede > emulador)
tools/android_device.sh status
tools/android_device.sh resolve tv || tools/android_device.sh emulator up tv
# 3. instalar e abrir
tools/android_device.sh install tv
tools/android_device.sh open tv
```

4. No T3: `device_open` com o serial e navegue pelo `agent-device`
   (`tv-remote press` na TV). Fora do T3: `tools/android_device.sh keys`.
5. Evidência: `agent-device screenshot` ou `record start/stop` (ou
   `tools/android_device.sh shot`). Olhe cada captura: foco visível, nada
   cortado, estado vazio/erro/carregando.
6. Diagnóstico: `tools/android_device.sh logs <alvo>`; diagnósticos do app
   em `files/diagnostics/events.jsonl` do pacote.
7. Encerrar (seção 9).

### Medir desempenho

Em build release, painel do T3 fechado, aparelho físico:

```bash
export STREAMWORKS_APP_ID=com.streamworks.android   # release
tools/android_device.sh gfx tv reset
tools/android_device.sh keys tv down down right right right right left left left left up up
tools/android_device.sh gfx tv dump      # quadros lentos e p50/p90/p95
tools/android_device.sh mem tv           # PSS
adb -s <serial> logcat -d | grep 'Displayed com.streamworks.android'
```

Registre resultado, build e SHA na tarefa (`ATV-09`, `UX-01`, `UX-10`).

### Bancada antes/depois

Os comandos acima servem para olhar um número. Para o registro de uma tarefa
(processo em `docs/platforms/android-delivery.md`), use a bancada, que repete
o mesmo roteiro e grava um JSON por medição:

```bash
bench=~/.local/share/streamworks/android-bench
tools/android_bench.sh tv antes            # no main, antes da primeira linha
tools/android_bench.sh tv depois           # no ramo da tarefa, mesmo aparelho
python tools/android_bench_report.py \
  "$bench/antes/bench.json" "$bench/depois/bench.json" \
  --out docs/assets/android-bench/<data>-<tarefa>
```

O diretório de `--out` do relatório vale sozinho: `report.md`, `chart.svg`,
`report.html` e as capturas copiadas para `antes/` e `depois/`. É ele que se
versiona; os `bench.json` ficam fora do repositório.

- `android_bench.sh <phone|tv> <rótulo>` segura a trava do aparelho do começo
  ao fim, no próprio processo; uma segunda bancada no mesmo alvo recusa
  (exit 4) sem tocar nele. `Ctrl-C` ou `kill` param a bancada na hora, sem
  gravar `bench.json`.
- Sai com 5, sem gravar nada, se o app não está instalado, não abre ou cai
  antes de medir.
- Na caixa MXQ, `displayed_ms` e `fully_drawn_ms` saem `null`: a ROM não
  grava as linhas `Displayed` do `ActivityManager` no logcat. Vale o
  `cold_start_ms` (`TotalTime` do `am start -W`).
- Por rodada (`--runs`, padrão 3): abertura a frio (`am start -W`,
  `Displayed`, `Fully drawn`), espera de `--settle` segundos (padrão 45), PSS
  e heaps, a sequência de teclas do plano repetida até `--min-frames` quadros
  (padrão 300), percentis do `gfxinfo` e PSS de novo. No fim, capturas da
  tela inicial, das fileiras e da ficha (`--no-shots` pula).
- **Só teclas**, como manda a caixa. Nunca desinstala nem limpa dados.
- Tamanho dos dados e carga do catálogo (`home_slice_loaded` → `cache_loaded`
  no diagnóstico) precisam de `run-as` (build depurável) ou `su`; sem os
  dois, ficam `null` no JSON.
- O `bench.json` (`streamworks_android_bench_v1`) não leva serial, endereço
  nem host. Mesmo assim, olhe as capturas antes de versionar: elas mostram o
  catálogo que estiver no aparelho.
- `git_sha` é o HEAD do checkout de onde a bancada rodou (`git_dirty` diz se
  havia mudança não commitada), não o commit do APK. O que distingue dois
  builds é `apk_sha256`, o hash do APK instalado. `debuggable` e `physical`
  dizem se a medição vale como desempenho.
- `android_bench_report.py` lista como regressão o que piorou além da
  margem (±5% em memória, ±2 ms em tempo de quadro, ±5% no resto) e, à
  parte, a métrica que tinha medição no antes e não tem no depois. Avisa
  quando o APK é o mesmo nos dois lados e quando aparelho ou tipo de build
  diferem. `--fail-on-regression` sai com 3 nos dois primeiros casos.
- `--play <url>` (reprodução de stream sintético) ainda não mede: grava
  `"playback": null`.

## 9. Ao terminar

- [ ] `agent-device close` e `device_close` (sem `shutdown`) de todo
      aparelho aberto no painel.
- [ ] `tools/android_device.sh emulator down` se ligou emulador;
      `status` mostra "emulador ligado: nenhum".
- [ ] `tools/android_device.sh lock-status` mostra "livre" nos aparelhos
      que você usou.
- [ ] Nada instalado no Moto G7 além do StreamWorks; nenhum dado apagado.
- [ ] Capturas versionadas sem dado real (fonte, servidor, credencial,
      apps pessoais).
- [ ] Na resposta ao dono: aparelho e via usados (USB, rede, emulador),
      build, o que foi verificado e as evidências.
