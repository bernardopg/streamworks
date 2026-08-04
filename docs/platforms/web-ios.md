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
