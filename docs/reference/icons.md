# Ícones e identidade visual

Todos os ícones do StreamWorks derivam de poucos arquivos mestres por scripts
determinísticos. Editar um mestre e rodar o script propaga a mudança para
todas as plataformas — nunca editar PNGs ou vector drawables gerados diretamente.

## Arquivos mestres

| Mestre | Formato | Gera | Plataforma |
| ------ | ------- | ---- | ---------- |
| `assets/streamworks.png` | PNG 1254×1254, fundo transparente | PWA, freedesktop hicolor, tray, favicon | Hub, Linux |
| `assets/streamworks-tray.svg` | SVG 64×64, simplificado | Tray icons (16–64 px + HiDPI) | Hub |
| `assets/streamworks-android-fg.svg` | SVG 108×108, viewport adaptive | `ic_launcher_foreground.xml`, mipmaps, fastlane | Android |
| `assets/streamworks-android-mono.svg` | SVG 108×108, silhueta | `ic_launcher_monochrome.xml` | Android |

As cores canônicas são:

| Cor       | Hex       | Uso                          |
| --------- | --------- | ---------------------------- |
| Verde     | `#55F36A` | Arcos de sinal, play triangle |
| Roxo      | `#A855F7` | Metade esquerda do diamante   |
| Ciano     | `#22D3EE` | Metade direita do diamante    |
| Diamante  | `#0B1320` | Preenchimento do diamante     |
| Fundo     | `#07070D` | Background do adaptive icon   |

## Pipeline do Hub e Linux

```bash
tools/generate_brand_assets.sh
```

Lê `assets/streamworks.png` e gera:

- **PWA**: `apps/hub/src/renderer/public/icons/icon-{192,512}.png`,
  `icon-{192,512}-maskable.png` (com 20% de padding), favicons e
  `apple-touch-icon.png`.
- **Freedesktop**: `assets/icons/hicolor/{N}x{N}/apps/streamworks.png` para
  todo tamanho declarado no `index.theme` (16–512).
- **Electron/Hub**: `apps/hub/build/icons/{N}x{N}.png` (via
  `tools/prepare_electron_icons.sh` no build).
- **Tray**: `streamworks-tray-{16,22,24,32,48,64}.png` +
  `@2x`/`@3x` a partir de `streamworks-tray.svg`.

Requer ImageMagick 7 (`magick`).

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
  mipmap-anydpi/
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

### Por que `mipmap-anydpi` sem `-v33`

O diretório `mipmap-anydpi` atende todas as APIs 26+ e inclui `<monochrome>`.
Antes existia `mipmap-anydpi-v33` que sobrescrevia o ícone na API 33+
**removendo** o monochrome — um bug que quebrava themed icons no Android 13+,
exatamente a plataforma que os introduziu. O lint suppression
`tools:ignore="MonochromeLauncherIcon"` mascarava o problema. A correção foi
remover o `-v33` inteiro.

### PNGs de densidade

Sem os PNGs em `mipmap-{density}`, dispositivos pré-Android 8.0 (API < 26)
não suportam adaptive icons e ficam sem ícone de launcher ou usam o ícone
padrão do sistema. Os PNGs são a única fonte do ícone nessas versões.

## Validação

```bash
# Android
cd apps/android && ./gradlew lintDebug assembleDebug --no-daemon

# Hub
cd apps/hub && npm run build
```

O lint do Android avisa sobre `MonochromeLauncherIcon` se o adaptive XML
estiver sem `<monochrome>`.
