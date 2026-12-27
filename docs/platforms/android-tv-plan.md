# Plano: Android 7+ e Android TV

Status: aberto em 2026-12-03 e revisado em 2026-12-04. As tarefas vivem em
[`.tasks/android/`](../../.tasks/android/ATV-00-android-tv.md) (épico
`ATV-00`, milestone M4). Este documento guarda o porquê, as medições e o
desenho técnico; o checklist de cada entrega fica na tarefa.

## Objetivo

Um único APK que:

1. instala e funciona do **Android 7.0 (API 24)** ao Android 17 (API 37);
2. é operável **só com o controle remoto** (D-pad, OK, voltar, menu e
   teclas de mídia) em Android TV, Google TV, Fire TV e caixas genéricas;
3. fica fluido em caixa barata (4× Cortex-A7, 1 GB de RAM, GPU Mali-400 só
   com OpenGL ES 2.0, saída 720p) sem perder o visual do celular;
4. continua idêntico no celular: nada do modo TV vaza para o toque.

## Aparelhos-alvo

| Classe | Exemplo | API | Tela | Papel no plano |
| --- | --- | --- | --- | --- |
| Caixa barata | RK3229, 1 GB, Mali-400 | 25 (7.1.2) | 1280×720 a 160 dpi | Pior caso de desempenho; aceitação física |
| Caixa Android 7.0 | Amlogic S905 de 2017 | 24 | 1080p | Piso de compatibilidade; emulador API 24 |
| Android TV | Mi Box, Chromecast com Google TV | 28–34 | 1080p/4K | Experiência de referência |
| Fire TV | Fire OS 7/8 | 28/30 | 1080p | Sem Google Play Services |
| Celular | Moto G7 até Pixel atual | 26–37 | toque | Não pode regredir |

Caixa de referência (medida em 2026-12-03): Rockchip RK3229 (4× Cortex-A7
32-bit a 1,2 GHz), **1 GB de RAM** com zram, GPU Mali-400 MP2, Android 7.1.2
`userdebug`, sem Google Play Services, Ethernet 100 Mbit, ABIs
`armeabi-v7a`/`armeabi`. Ela reporta `UI_MODE_TYPE_TELEVISION` e
`android.software.leanback_only`, mas **não** `android.software.leanback`, e
declara `touchscreen`. O repositório da caixa (privado, fora deste) guarda
o roteiro de teste, os scripts de captura HDMI e as armadilhas da ROM.

## Matriz de compatibilidade: SDK, Java e dependências

| Item | Valor | Observação |
| --- | --- | --- |
| `minSdk` | **24** (Android 7.0) | era 26 |
| `targetSdk` | 37 | sem mudança |
| `compileSdk` | 37.2 | estável mais nova; o Compose 1.13 exige ≥ 37.1 |
| Java/Kotlin (bytecode) | 26 | o D8 converte o bytecode para dex de qualquer API: lambdas, métodos default e afins funcionam no 7.0 |
| JDK de build | 26 ou superior (local: 27) | só afeta o build; o aparelho roda ART, não a JVM |
| APIs da biblioteca Java | conferidas pelo lint `NewApi` | `java.time`, `List.of`, `String.repeat` etc. não existem no 7.x |
| Core library desugaring | **desligado** | hoje o código não usa `java.time` nem streams; ligar só se aparecerem |
| Dependências | manifest merger aceita 24 | Compose BOM 2026.11.01, Media3 1.11.1, OkHttp 5.5.1, Coil 3.6.3, security-crypto 1.1.0, Cast 23.0.0 |
| ABIs | Kotlin puro; a única `.so` é a do `androidx.graphics:graphics-path` | o APK universal serve ARM 32-bit, ARM 64 e x86 |

### Qual Java roda no aparelho

Nenhum. Aparelhos Android não executam JDK nem JVM: rodam o ART, que
executa bytecode **dex**. Por isso a pergunta "qual JDK é compatível com o
Android 7?" se divide em três:

| Camada | Onde vive | O que vale para o StreamWorks |
| --- | --- | --- |
| JDK de build | só na máquina e no CI | **JDK 26 ou superior** (local: 27). O AGP e o Kotlin rodam nele. O JDK 17 padrão do sistema falha (`source 26`). |
| Nível da linguagem (bytecode) | `compileOptions`/`jvmTarget` = 26 | O D8 converte o bytecode Java 26 em dex compatível com o `minSdk`. Lambdas, métodos default/estáticos em interface e afins funcionam no 7.0. |
| Biblioteca Java do aparelho | `libcore` do Android, fixa por versão | Decide quais classes existem em runtime. É aqui que o 7.x limita. |

Biblioteca Java disponível por versão do Android:

| Android | API | Biblioteca no aparelho |
| --- | --- | --- |
| 7.0 / 7.1 | 24 / 25 | Base OpenJDK equivalente a boa parte do Java 8: `java.util.function`, `java.util.stream`, `Optional`, `CompletableFuture`. **Sem** `java.time` e `java.nio.file`. |
| 8.0 | 26 | Acrescenta `java.time`, `java.nio.file`, `MethodHandle`. |
| 11 | 30 | Acrescenta `List.of`, `Set.of`, `Map.of` e outras APIs do Java 9–11. |
| 13 em diante | 33+ | Partes do Java 11 a 17 continuam chegando por versão. |

Regras práticas:

- O lint `NewApi` reprova qualquer chamada a uma API acima do `minSdk`; o
  gate do Android roda com ele.
- Se um dia o código precisar de `java.time` ou streams completos no 7.x,
  ligar o *core library desugaring*
  (`isCoreLibraryDesugaringEnabled = true` + `desugar_jdk_libs`), que embute
  essas classes no APK. Hoje não é necessário.
- A biblioteca padrão do Kotlin e as do AndroidX vão dentro do APK e não
  dependem da versão do aparelho.

O que mudou no código para a API 24 (ATV-01):

- `res/mipmap-anydpi` → `res/mipmap-anydpi-v26`: o `aapt2` recusa
  `<adaptive-icon>` abaixo da API 26. Os PNGs de `mipmap-*dpi` já eram o
  fallback.
- PiP: `PictureInPictureParams` e `enterPictureInPictureMode(params)` só
  existem a partir da API 26. `createPipParams` ganhou `@RequiresApi(O)`;
  `updatePipEligibility`, `enterPip` e `MainActivity.onUserLeaveHint` saem
  cedo abaixo da API 26. No 7.x o player pausa ao sair, como já fazia em
  aparelhos sem PiP.
- Atributos de manifesto da API 25+ (`roundIcon`, `shortcuts`,
  `foregroundServiceType`) são ignorados pelo 7.0 sem erro.

Verificação de ATV-01 em 2026-12-04, emulador Android TV API 24 (perfil da
caixa, abaixo) com o APK debug: instala, abre em 660 ms (`Displayed`), monta
o catálogo (802 canais de 88 fontes), navega pelo D-pad e sai com HOME
durante a ficha aberta sem crash. O mesmo emulador já mostra os problemas
de TV deste plano:

- herói com o layout do celular: logo e texto espremidos numa coluna à
  esquerda, alinhados à direita, e o resto da faixa vazio (ATV-05);
- o indicador circular de sincronização fica parado no topo da grade
  (ATV-07);
- ao abrir a ficha do canal, o foco continua no cartão de trás e OK não
  aciona "Assistir agora" (ATV-04, reproduzido sem a caixa física);
- a grade de "Em Destaque" usa células largas com logo pequeno e muito
  espaço vazio a 1280 dp (ATV-05).

Riscos de plataforma que não aparecem no lint:

- **HTTPS no 7.x (ATV-10).** O Android 7.0 e o 7.1.0 não têm a ISRG Root X1,
  e nenhum 7.x tem a ISRG Root X2. Certificados Let's Encrypt (inclusive os
  do `tailscale serve`, cadeia ECDSA até a X2) falham no OkHttp. Correção:
  X1 e X2 como `<trust-anchors>` extras no `network_security_config.xml`,
  sem tirar as raízes do sistema.
- **TLS 1.3** só existe a partir do Android 10. O backend precisa continuar
  aceitando TLS 1.2 com ECDHE P-256; conferir com
  `openssl s_client -tls1_2 -groups P-256` antes de publicar.
- **Sem Google Play Services** (caixas genéricas e Fire TV): o Cast precisa
  falhar em silêncio. A caixa de referência abriu o app sem GMS em 2026-12-03.
- **PiP na TV com Android 7.** O 7.0 tem `enterPictureInPictureMode()` sem
  parâmetros só para Android TV. Fora do escopo: o ganho é pequeno.

## Desenho da experiência na TV (10-foot UI)

Princípios:

- **Mesmo app, outro modo.** `isTelevision(context)` decide o modo uma vez
  por processo: `UiModeManager.currentModeType == UI_MODE_TYPE_TELEVISION`,
  ou `FEATURE_LEANBACK`, ou `android.software.leanback_only`. O resultado
  vai num `LocalFormFactor` (`PHONE`, `TABLET`, `TV`) ao lado do
  `LocalDeviceProfile` que já existe (tier `LOW`/`MID`/`HIGH`).
- **Foco sempre visível.** Na TV, um `IndicationNodeFactory` na raiz
  (`LocalIndication`, `TvFocusIndication`) desenha um véu claro no item
  focado, dentro do recorte do componente, em vez do ripple de baixa
  opacidade, que some sobre `SW.Surface`; o `focusHalo` acrescenta o
  contorno branco de 3 dp com o raio certo. No celular nada muda. A escala no
  foco fica para os componentes do UX-02, onde a ordem com o `clip` é nossa.
- **Foco previsível.** Toda tela define o foco inicial (`FocusRequester`),
  todo overlay prende o foco (`focusGroup` + `onExit` cancelado) e devolve
  o foco a quem o abriu, e cada fileira lembra o último item focado
  (`focusRestorer`).
- **Voltar é hierárquico.** Player → ficha → fileira → topo da tela inicial
  → "Aperte voltar de novo para sair". Nunca fecha o app de primeira.
- **Área segura de overscan.** Conteúdo a 48 dp das laterais e 27 dp do
  topo e da base (5% em 960×540 dp). Fundos e o herói podem sangrar.
- **Escala por largura, não por densidade.** A caixa de referência tem
  1280×720 dp (160 dpi); uma TV 1080p comum tem 960×540 dp. Medidas de
  cartão e tipografia saem de uma escala derivada da largura, para a tela
  ter o mesmo enquadramento nos dois.

Estrutura da tela inicial na TV:

- **Trilho de navegação** à esquerda, recolhido em ícones e expandido ao
  receber foco: Início, Ao vivo, Filmes, Séries, Favoritos, Buscar,
  Configurações. Substitui o drawer de toque.
- **Herói** no topo com auto-avanço que **para enquanto qualquer item do
  herói tem foco** e quando o tier é `LOW`. OK abre exatamente o canal
  mostrado.
- **Fileiras** (`LazyRow`) de cartões 16:9 com logo, nome e "agora/a seguir"
  do EPG quando houver. O cartão focado fica inteiro na tela, com o vizinho
  aparecendo (rolagem com margem via `BringIntoViewSpec`).
- **Ficha do canal** como tela com foco próprio: "Assistir agora" focado ao
  abrir; fontes alternativas como chips navegáveis; favorito.

Player na TV:

| Tecla | Ao vivo | VOD |
| --- | --- | --- |
| OK / Play-Pause | mostra controles com foco no play / pausa | mostra controles / pausa |
| Cima / Baixo (controles ocultos) | próximo / anterior da categoria do canal | mostra controles |
| `CHANNEL_UP` / `CHANNEL_DOWN` | próximo / anterior (como o número do canal) | — |
| Esquerda / Direita (controles ocultos) | mostra controles | −10 s / +10 s (segurar acelera) |
| Menu | ajustes do player (fonte, legenda, áudio, qualidade) | idem |
| `INFO` / `GUIDE` | painel do canal com EPG | detalhes do título |
| Voltar | oculta controles; com controles ocultos, sai do player | idem |

Controles somem após 4 s sem tecla. Troca de canal mostra um banner com
número, logo e posição na lista por 3 s (o programa atual entra com o EPG).

Implementado na ATV-06 (2026-12-04); `INFO`/`GUIDE` entrou em 2026-12-06 como um
painel que não recebe foco, com "agora" e "a seguir" vindos de
`/catalog/api/guide`. O mapa vive em
`PlayerKeys.kt` (`playerKeyAction`) e é testado na JVM. A lista de zapping é a
categoria mais específica que contém o canal; um canal aberto por "Continue
assistindo" é achado pelo id da variante. Na TV, todo BACK vai ao
`OnBackPressedDispatcher`. Sem isso, o Compose o transformava em "sair do
foco" quando havia item focado, e o voltar parecia não funcionar.

Busca na TV: teclado do próprio app (`TvKeyboard`), com uma tecla por alvo de
foco. O plano original era abrir o teclado do sistema, mas a caixa de
referência só tem o teclado de toque (LatinIME), que o D-pad não opera
(2026-12-06). Resultados em lista abaixo do teclado. Busca por voz só quando
`RecognizerIntent` existir (não existe sem GMS), senão o botão some.

Visual moderno e leve:

- Tema escuro existente (`SW.*`) com contraste AA para texto sobre cartões.
- Tipografia TV: título de tela 28 sp, título de cartão 16 sp, corpo 14 sp,
  rótulo mínimo 12 sp a 960 dp de largura.
- Em `DeviceTier.LOW`: sem blur, sem backdrop rico, sem shimmer infinito
  (placeholder estático), gradientes pré-renderizados em vez de recalculados
  a cada quadro, sombras trocadas por contorno.
- Animações de foco curtas (150 ms) e só em `graphicsLayer` (escala e
  alfa), sem relayout.

Integração com o lançador:

- `LEANBACK_LAUNCHER` e `android:banner` (320×180) já existem; conferir o
  banner no lançador do Android TV e do Google TV.
- Mais tarde (opcional): canais de favoritos na tela inicial do Android TV
  (`androidx.tvprovider`, API 26+), sem impacto no 7.x.

## Desempenho e memória

Linha de base da caixa de referência (2026-12-03, `dumpsys gfxinfo`, 3× a
sequência baixo baixo, direita ×4, esquerda ×4, cima cima, release 1.20.0):

| GPU | Quadros lentos | p50 | p90 | p95 |
| --- | --- | --- | --- | --- |
| 200 MHz (padrão da ROM) | 37% | 26–27 ms | 44 ms | 44–46 ms |
| 400 MHz fixo | 30–32% | 26–29 ms | 42–44 ms | 44–48 ms |

A GPU não é o gargalo: a mediana fica em ~27 ms mesmo a 400 MHz. Um app de
IPTV comercial, na mesma caixa e sequência, fica em 6–8% de quadros lentos e
p90 de 22–30 ms. Suspeitos: recomposição da tela inicial a cada tecla, o
spinner do topo animando sem parar (ATV-07) e os gradientes do herói.

Metas (ATV-09), medidas em build **release** na caixa de referência:

| Métrica | Meta |
| --- | --- |
| Quadros lentos na sequência acima | ≤ 10% |
| p90 do tempo de quadro | ≤ 33 ms |
| PSS na tela inicial com catálogo carregado | ≤ 200 MB |
| Abertura a frio até a tela inicial (`Displayed`) | ≤ 1,5 s (medido 1,2 s) |
| Tempo até o primeiro quadro de vídeo, HLS 720p | ≤ 3 s em rede local |

Alavancas, em ordem de custo/benefício:

1. **Baseline Profile** (`androidx.profileinstaller` + módulo
   `:baselineprofile`). O ART usa perfis desde a API 24; compila de antemão
   o caminho de abertura, rolagem e foco do Compose. Gerar num emulador
   API 33+ e instalar em todos.
2. **Cortar recomposição**: chaves estáveis nas listas, lambdas lembradas,
   leitura de estado de rolagem/foco só em `graphicsLayer`/`drawBehind`,
   `derivedStateOf` para o que muda a cada tecla. Conferir com o
   *Layout Inspector* (contagem de recomposições).
3. **Nada animando ocioso**: spinner com prazo (ATV-07), shimmer estático no
   `LOW`, herói parado com foco.
4. **Imagens do tamanho do cartão**: Coil com `size` explícito, cache de
   memória limitado (15% do heap normal no `LOW`, sem contar o `largeHeap`), `allowRgb565` no `LOW`.
5. **Catálogo**: medir o PSS com 30 mil canais; se passar da meta, montar
   as fileiras sob demanda e não manter o snapshot inteiro em memória.
6. **Player**: `SurfaceView` (já usado pelo Media3), resolução máxima
   limitada à tela física (`setViewportSizeToPhysicalDisplaySize`),
   decodificador de hardware (`OMX.rk.*` na caixa) com
   `setEnableDecoderFallback(true)`, buffers menores no `LOW`
   (`DefaultLoadControl` 15–30 s).
7. **Dependências**: `androidx.leanback` está no `build.gradle.kts` mas não
   é usado pelo código Kotlin; remover se o R8 confirmar que nada o
   referencia (APK menor e menos dex na abertura).

## Fases, tarefas e ordem

| Tarefa | Entrega | Depende de | Antigo |
| --- | --- | --- | --- |
| ATV-01 | Compatibilidade API 24: build, lint e instalação | — | F1 |
| ATV-02 | Emulador Android TV API 24 e gate de CI | ATV-01 | F8 (parte) |
| ATV-03 | Modo TV e foco visível em todas as telas | ATV-01 | F2 |
| ATV-04 | Ficha do canal e overlays operáveis pelo D-pad | ATV-03 | F3 |
| ATV-05 | Tela inicial 10-foot: trilho, herói, fileiras | ATV-03 | F4 |
| ATV-06 | Player com controle remoto | ATV-04 | — |
| ATV-07 | Sincronização com prazo, sem spinner eterno | — | F5 |
| ATV-08 | Reprodução no hardware fraco | ATV-04, ATV-06 | F6 |
| ATV-09 | Fluidez e memória em 1 GB (Baseline Profile) | ATV-05 | F7 |
| ATV-10 | HTTPS do servidor no Android 7.x | ATV-01 | F9 |
| ATV-11 | Busca, configurações e conexão com o D-pad | ATV-03 | — |
| ATV-12 | Distribuição para Android 7+ e TV | ATV-01 a ATV-11 | F8 |

Ordem recomendada: **ATV-01 → ATV-02 → ATV-03 → ATV-04 → ATV-07 → ATV-10 →
ATV-05 → ATV-06 → ATV-11 → ATV-08 → ATV-09 → ATV-12**. ATV-01 a ATV-04
destravam "abrir um canal com o controle" na caixa; ATV-07 e ATV-10
destravam o modo conectado; ATV-08 e ATV-09 exigem medir no aparelho.

Decisão de distribuição (ATV-12): **APK único com `minSdk` 24**, em vez de
um flavor `legacy`. Um artefato, uma assinatura, e o lint `NewApi` impede
regressão. O custo foi só o das guardas de PiP e do diretório de ícones.

## Como testar

Aparelhos de teste, ordem de conexão (USB → rede → emulador), um emulador
por vez e o painel do T3 Code: skill
[`streamworks-android-devices`](../../.agents/skills/streamworks-android-devices/SKILL.md)
e `tools/android_device.sh`. Os comandos abaixo mostram o que o script faz.

### Emulador Android TV API 24

Criado no SDK do `/mnt/devcache` (o `~/Android` aponta para lá), com o perfil
da caixa de referência: 1280×720, 160 dpi, 1 GB, 4 núcleos, D-pad.

```bash
sdkmanager "system-images;android-24;android-tv;x86"
avdmanager create avd -n streamworks-atv-api24 \
  -k "system-images;android-24;android-tv;x86" -d tv_720p
# config.ini: hw.ramSize=1024 hw.lcd.density=160 hw.lcd.width=1280
#             hw.lcd.height=720 hw.cpu.ncore=4 hw.dPad=yes hw.keyboard=yes
#             hw.gpu.mode=swiftshader_indirect vm.heapSize=192
emulator -avd streamworks-atv-api24 -no-window -no-audio -no-snapshot -port 5584
adb -s emulator-5584 install -r app/build/outputs/apk/debug/app-debug.apk
adb -s emulator-5584 shell am start -n com.streamworks.android.debug/com.streamworks.android.MainActivity
adb -s emulator-5584 shell input keyevent DPAD_DOWN DPAD_CENTER BACK
adb -s emulator-5584 exec-out screencap -p > tela.png
```

O emulador x86 confere compatibilidade, foco e fluxo. **Não** serve para
medir fluidez: a CPU do host e o SwiftShader não se parecem com um
Cortex-A7 com Mali-400. Desempenho só vale medido na caixa.

### Caixa física

- ADB só pela rede; o `adbd` da caixa de referência atende um cliente por
  vez.
- Tela por captura HDMI USB; interação só por teclas
  (`adb shell input keyevent`). **Nunca `input tap`**: nessa ROM ele
  derruba o `system_server`. `uiautomator dump` não termina enquanto houver
  animação infinita (ATV-07).
- Medir com `dumpsys gfxinfo com.streamworks.android framestats`,
  `dumpsys meminfo com.streamworks.android` e o `Displayed` do logcat,
  sempre em build release.

## Gates por tarefa

| Tarefa | Gate |
| --- | --- |
| ATV-01 | `testDebugUnitTest lintDebug assembleDebug` sem `NewApi`; instala e abre no emulador API 24; PiP intacto em API 26+ |
| ATV-02 | AVD documentado; job de CI com smoke instrumentado em API 24 TV |
| ATV-03 | Captura: cada seta move um destaque visível em todas as telas; celular sem diferença de snapshot |
| ATV-04 | Ficha operável só com D-pad; voltar fecha e devolve o foco ao cartão |
| ATV-05 | Do herói ao canal tocando em ≤ 5 teclas; herói parado com foco |
| ATV-06 | Zapping, pausa, busca e ajustes só com o controle; teclas de mídia |
| ATV-07 | Servidor parado: erro visível em ≤ 30 s e nenhuma animação ociosa |
| ATV-08 | HLS e MPEG-TS 720p/1080p com decodificador de hardware; quadros perdidos registrados |
| ATV-09 | Metas da tabela de desempenho na caixa, em release |
| ATV-10 | Conectar a um servidor Let's Encrypt num 7.x sem raiz instalada no sistema |
| ATV-11 | Buscar, conectar servidor e mudar ajustes só com o controle |
| ATV-12 | Docs e site dizem "Android 7.0 ou mais novo"; release publicada com o APK |

## Fora do escopo do app, mas encontrado

- **Tailscale no Android 7.** O app oficial atual exige API 26, e a última
  versão que instala no 7.x não desenha a interface numa GPU só com
  GLES 2.0. Na caixa de referência roda o `tailscaled` Linux oficial (ARM)
  como daemon. Documentar o caminho em `android.md` junto com ATV-12.
- **Porta do servidor no Tailscale.** O endereço `https://<máquina>.ts.net`
  precisa apontar para o gateway do StreamWorks, não para outro serviço da
  mesma máquina. Decisão operacional do dono, registrada no backlog local.
