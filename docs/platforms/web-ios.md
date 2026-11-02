# Web, iPhone e iPad

O renderer do Hub é servido como PWA pelo backend Python. Não há uma segunda UI
web e não é necessário macOS/Xcode para usar o StreamWorks no iOS.

## Iniciar

```bash
streamworks web                    # LAN, porta 8472
streamworks web --local            # somente 127.0.0.1
streamworks web --port 9000
streamworks web --rebuild
```

Na mesma rede, abra no Safari:

```text
http://IP-DO-HOST:8472/app/
```

Use **Compartilhar → Adicionar à Tela de Início**. O manifest fornece ícones
`any` e `maskable`, orientação responsiva e modo standalone.

## Playback

Safari usa HLS nativo quando possível. Fontes incompatíveis passam pelo
`/stream-transcode`, que entrega H.264/AAC; portanto FFmpeg precisa estar
instalado no host. Proxies resolvem CORS, redirects e segmentos relativos.

Consulte [Playback](../architecture/playback.md) para a ordem completa de
fallbacks.

No iPhone e no iPad o player tenta primeiro o HLS nativo (AVFoundation) e só
depois o hls.js. É esse caminho que libera:

- **Picture-in-Picture**: botão no player. O iPhone não tem a API padrão
  (`requestPictureInPicture`); o Hub usa `webkitSetPresentationMode`.
- **Tela cheia** no player nativo do iOS (`webkitEnterFullscreen`), também no
  iPad.

Limites do iOS para PiP:

- **Só numa aba do Safari.** No app adicionado à Tela de Início
  (`display: standalone`) o WebKit não oferece PiP
  ([WebKit 303885](https://bugs.webkit.org/show_bug.cgi?id=303885)); o botão
  some e a gaveta do player explica.
- **PiP automático ao sair do app só a partir da tela cheia nativa.** Com o
  vídeo inline, sair do Safari pausa o vídeo; toque em tela cheia antes de
  deslizar para a Tela de Início, ou use o botão de PiP.
- **AirPlay** pelo controle nativo.

O iOS só toca com som dentro de um toque. Como o `play()` chega depois do
probe, o vídeo começa mudo e aparece **Ativar som**. Na primeira carga do
`/stream-transcode` (probes + 1º segmento) o player espera uma segunda vez antes
de trocar de fonte, e os probes de cada URL ficam em cache por 10 min.

## Layout no celular e no tablet

- Celular em pé: grade com 3 colunas, filtros numa linha, seletor de fontes e
  listas de filtro como folha inferior, e barra de abas (Início, Ao vivo,
  Cinema, Buscar, Menu) no lugar do hambúrguer.
- Celular deitado: cards compactos em 5 colunas (a variante `roomy` exige
  altura acima de 500 pt para usar os cards grandes).
- iPad em pé: menu lateral como trilho de ícones e 4 colunas; em paisagem, o
  menu completo.
- Campos de texto usam 16 px em telas de toque para o Safari não dar zoom.

## Rede e segurança

- O modo LAN aceita somente clientes de ranges privados, loopback, link-local
  e Tailscale.
- Endpoints mutáveis exigem token/cookie de controle.
- Streams, catálogo e APIs permanecem network-first; o service worker guarda
  apenas o shell necessário para reabrir a interface.
- Chromium exige HTTPS (ou localhost) para promover instalação PWA. Safari
  permite adicionar à Tela de Início na rede local.

Diagnóstico do browser: `http://IP-DO-HOST:8472/app/diag.html`.

## Onde a PWA existe (e onde não existe)

A PWA é servida pelo backend Python que você mesmo inicia com `streamworks
web`. Ela **não** está publicada no droplet: o Caddy remoto expõe apenas
playlists, o dashboard operacional e as rotas de leitura do catálogo. Não
existe `https://<host>/app`. Consulte
[Topologia de frontend](../architecture/overview.md#topologia-de-frontend).
