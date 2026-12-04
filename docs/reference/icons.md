# Ícones

Todos os ícones do StreamWorks derivam de poucos arquivos mestres vetoriais
por scripts determinísticos. Editar um mestre e rodar o script propaga a
mudança para todas as plataformas; nunca edite PNGs ou vector drawables
gerados. Cores, tipografia e as peças de divulgação estão em
[Identidade visual e media kit](brand.md).

## Arquivos mestres

| Mestre | Formato | Gera | Plataforma |
| ------ | ------- | ---- | ---------- |
| `assets/brand/streamworks-icon.svg` | SVG 1024×1024, tile arredondado com moldura | hicolor de 32 px para cima, PWA, favicon 32/48, `assets/streamworks.png` | Hub, Linux |
| `assets/brand/streamworks-icon-small.svg` | SVG 1024×1024, tile com losango e play | hicolor de 16 a 24 px e favicon 16 | Hub, Linux |
| `assets/brand/streamworks-icon-bleed.svg` | SVG 1024×1024, fundo até a borda | `apple-touch-icon` e ícones *maskable* da PWA | iOS, Android (PWA) |
| `assets/streamworks-tray.svg` | SVG 64×64, simplificado | Tray icons (16–64 px + HiDPI) | Hub |
| `assets/streamworks-android-fg.svg` | SVG 108×108, viewport adaptive | `ic_launcher_foreground.xml`, mipmaps, fastlane | Android |
| `assets/streamworks-android-mono.svg` | SVG 108×108, silhueta | `ic_launcher_monochrome.xml` | Android |

Os três SVGs de `assets/brand/` saem de `tools/brand/build_brand.py`, que
declara o traçado do símbolo uma única vez. O SVG do Android usa o mesmo
traçado, só com cores sólidas, porque vector drawable não tem filtro nem o
conversor aceita gradiente.

### Por que o mestre deixou de ser PNG

Até a v1.15.0 o mestre era `assets/streamworks.png`, um raster de 1254×1254
em que o quadrado arredondado media 1080×1178 px: mais alto que largo e fora
do centro. Todo tamanho derivado herdava o formato torto, e cada plataforma
compensava de um jeito (tile dentro de tile no *maskable*, cantos duplos no
iOS). Agora o canvas é quadrado, o tile é centrado com margem de 6,25%, e as
plataformas que aplicam máscara recebem a versão até a borda.
`assets/streamworks.png` continua existindo, como exportação de 1024 px.

## Pipeline do Hub e Linux

```bash
python tools/brand/build_brand.py   # só depois de mudar o símbolo
tools/generate_brand_assets.sh
```

Cada tamanho é rasterizado direto do vetor (nunca redimensionado de outro
PNG):

- **PWA**: `apps/hub/src/renderer/public/icons/icon-{192,512}.png`, favicons,
  `icon-{192,512}-maskable.png` e `apple-touch-icon.png` (os três últimos da
  versão até a borda, com o símbolo dentro da zona segura de 80%).
- **Freedesktop**: `assets/icons/hicolor/{N}x{N}/apps/streamworks.png` para
  todo tamanho declarado no `index.theme` (16–512); até 24 px usa o ícone
  pequeno.
- **Electron/Hub**: `apps/hub/build/icons/{N}x{N}.png` (via
  `tools/prepare_electron_icons.sh` no build).
- **Tray**: `streamworks-tray-{16,22,24,32,48,64}.png` +
  `@2x`/`@3x` a partir de `streamworks-tray.svg`.
- **Media kit**: `assets/brand/png/`.

Requer `rsvg-convert` (librsvg) e ImageMagick 7 (`magick`).

## Pipeline do Android

### Editar no Inkscape

Os dois SVGs usam viewport 108×108 dp (canvas do adaptive icon do Android).
Cada SVG tem duas layers:

- **`#reference`**: guias da safe zone (círculo vermelho tracejado r=33,
  crosshair central). O conversor ignora esta layer.
- **`#icon`**: conteúdo do ícone. O conversor transforma cada `<path>` desta
  layer em um elemento `<path>` do vector drawable.

```bash
inkscape assets/streamworks-android-fg.svg    # foreground
inkscape assets/streamworks-android-mono.svg  # monochrome (Android 13+)
```

### Regras do SVG

1. **Viewport 108×108** — não mudar; é o canvas canônico do adaptive icon.
2. **Safe zone**: círculo de raio 33 centrado em (54,54). Tudo importante
   deve caber dentro — launchers podem recortar com máscara circular,
   squircle ou quadrado arredondado.
3. **Atributos**: usar `fill`, `stroke`, `stroke-width`, `stroke-linecap`,
   `stroke-linejoin` — o conversor mapeia para `android:fillColor`,
   `android:strokeColor` etc.
4. **Path data**: mesma sintaxe de SVG e Android (`d="M..."` → `android:pathData`).
   Sem conversão de coordenadas.
5. **Gradientes**: não suportados no conversor. Usar cores sólidas por path
   (o efeito de gradiente no diamante é obtido com dois paths de metade).

### Converter

```bash
python3 tools/svg_to_android_icon.py          # regenerar tudo
python3 tools/svg_to_android_icon.py --preview # + PNGs de preview
```

O script gera:

| Saída | Origem | Descrição |
| ----- | ------ | --------- |
| `res/drawable/ic_launcher_foreground.xml` | fg.svg | Vector drawable do adaptive foreground |
| `res/drawable/ic_launcher_monochrome.xml` | mono.svg | Vector drawable para themed icons |
| `res/mipmap-{density}/ic_launcher{,_round}.png` | fg.svg + bg | PNG fallback (mdpi 48 → xxxhdpi 192) |
| `fastlane/.../images/icon.png` | fg.svg + bg | Ícone 512×512 da loja |

Os PNGs são compostos do foreground sobre `#07070D` (mesma cor do background
do adaptive icon), garantindo consistência visual entre adaptive e legacy.

### Pré-visualizar

```bash
python3 tools/svg_to_android_icon.py --preview
xdg-open apps/android/icon_fg_preview.png    # foreground sobre fundo
xdg-open apps/android/icon_mono_light.png    # monochrome em tema claro
xdg-open apps/android/icon_mono_dark.png     # monochrome em tema escuro
```

Para preview no device:

```bash
cd apps/android && ./gradlew installDebug
```

## Estrutura do adaptive icon no Android

```text
res/
  mipmap-anydpi-v26/
    ic_launcher.xml           adaptive: background + foreground + monochrome
    ic_launcher_round.xml     idem (round mask)
  mipmap-mdpi/                PNG fallback 48×48 (API < 26)
  mipmap-hdpi/                PNG fallback 72×72
  mipmap-xhdpi/               PNG fallback 96×96
  mipmap-xxhdpi/              PNG fallback 144×144
  mipmap-xxxhdpi/             PNG fallback 192×192
  drawable/
    ic_launcher_foreground.xml   vector drawable (do SVG)
    ic_launcher_monochrome.xml   vector drawable (do SVG)
    tv_banner.xml                banner Android TV
  values/
    colors.xml                   ic_launcher_background = #07070D
```

### Por que `mipmap-anydpi-v26` e sem `-v33`

O diretório `mipmap-anydpi-v26` atende todas as APIs 26+ e inclui
`<monochrome>`. O sufixo `-v26` passou a ser obrigatório com o `minSdk` 24
(Android 7.0): sem ele o `aapt2` recusa `<adaptive-icon>`, que só existe a
partir da API 26.
Antes existia `mipmap-anydpi-v33` que sobrescrevia o ícone na API 33+
**removendo** o monochrome — um bug que quebrava themed icons no Android 13+,
exatamente a plataforma que os introduziu. O lint suppression
`tools:ignore="MonochromeLauncherIcon"` mascarava o problema. A correção foi
remover o `-v33` inteiro.

### PNGs de densidade

Sem os PNGs em `mipmap-{density}`, dispositivos pré-Android 8.0 (API < 26)
não suportam adaptive icons e ficam sem ícone de launcher ou usam o ícone
padrão do sistema. Os PNGs são a única fonte do ícone nessas versões, que o
app suporta desde o Android 7.0 (`minSdk` 24).

## Validação

```bash
# Android
cd apps/android && ./gradlew lintDebug assembleDebug --no-daemon

# Hub
cd apps/hub && npm run build
```

O lint do Android avisa sobre `MonochromeLauncherIcon` se o adaptive XML
estiver sem `<monochrome>`.
