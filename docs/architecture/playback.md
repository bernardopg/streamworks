# Playback no app Electron/React

Este documento descreve a arquitetura de reprodução do app desktop (`streamworks desktop`), com foco nos fallbacks usados para fontes IPTV live que funcionam no `mpv`, mas podem falhar no Chromium/Electron.

## Componentes envolvidos

| Arquivo | Responsabilidade |
| --- | --- |
| `apps/hub/src/renderer/src/components/VideoPlayer.tsx` | Decide o tipo efetivo do stream, inicializa `hls.js`, `mpegts.js`, player nativo ou `mpv`, e controla fallbacks. |
| `apps/hub/src/renderer/src/api/client.ts` | Monta URLs `iptv://stream` usadas pelo renderer para acessar streams via main process sem CORS. |
| `apps/hub/src/main/index.ts` | Registra o protocolo `iptv://`, faz probe de headers/redirects com `net.request`, reescreve manifests HLS e implementa relays/fallbacks. |
| `apps/hub/src/renderer/src/types/index.ts` | Tipos compartilhados do contrato de probe (`StreamProbeResult`). |
| `apps/hub/src/renderer/src/components/VideoPlayer.test.tsx` | Testes dos caminhos HLS, MPEG-TS, DASH, nativo, fallback e controles. |

## Fluxo de decisão do player

1. O renderer classifica a URL por extensão/conteúdo esperado (`detectKind`).
2. Quando a API Electron está disponível, `window.electron.streamProbe(url)` faz probe no main process.
3. O probe retorna `status`, `contentType` e, quando houver redirect, `finalUrl`.
4. Se `finalUrl` revelar um tipo mais específico que a URL original, o renderer troca o tipo efetivo. Exemplo: uma URL `.m3u8` que redireciona para `.ts` vira MPEG-TS live.
5. O player abre o caminho primário e só considera playback estabilizado quando o elemento `<video>` emite `loadeddata` — isto confirma que chegou frame real, não apenas que o manifest foi parseado.

## Ordem de fallback

### HLS (`.m3u8`)

Para `effectiveKind === 'hls'`, a ordem é:

1. `hls.js` com URL proxied (`iptv://stream?url=...`).
2. Se o HLS não emitir `loadeddata` em 8s ou emitir erro fatal, fallback para relay HLS→TS:
   - `iptv://stream?mode=hls-ts&url=...`
   - o main process concatena segmentos TS de um live HLS e entrega `video/mp2t` para `mpegts.js`.
3. Se o relay TS também não estabilizar, fallback final com ffmpeg:
   - `iptv://stream?mode=hls-transcode&url=...`
   - o main process roda `ffmpeg`, copia o vídeo e transcodifica só o áudio para AAC;
   - a saída é MP4 fragmentado (`video/mp4`) consumido pelo `<video>` nativo do Chromium.

### MPEG-TS direto (`.ts`, `.m2ts` ou redirect para `.ts`)

- O renderer usa `mpegts.js` com `iptv://stream?url=...`.
- O proxy não chama `arrayBuffer()` em streams binários infinitos; ele lê só o primeiro chunk para sniff e continua repassando o corpo como stream.

### DASH (`.mpd`)

- O renderer tenta a URL direta primeiro.
- Se falhar, tenta o proxy `iptv://stream`.
- Se o MPD usa DRM/Widevine sem licença, o app informa que o player embutido não consegue reproduzir.

### Vídeo progressivo

- No Electron, o renderer usa o `<video>` nativo com URL proxied (`iptv://stream`,
  com `Range`).
- No navegador (PWA, Safari/iOS), o renderer usa `/stream-transcode?vod=1`. O
  Safari abre 5–10 `Range` paralelos por arquivo; nas origens Xtream cada um
  refaz a cadeia de 302 até a CDN, estoura o timeout e já levou o Cloudflare da
  CDN a bloquear o IP do host. O backend lê o arquivo por uma conexão sequencial
  e entrega HLS EVENT completo (`-hls_list_size 0`, `#EXT-X-START:TIME-OFFSET=0`),
  com sessão de 30 min (`IPTV_TRANSCODE_VOD_TTL`) e um VOD ativo por vez.
- O `/hls-proxy` recalcula o fim do `Content-Range` a partir do `Content-Length`
  (`_consistent_content_range`): painéis Xtream respondem `bytes=0-1` com
  `Content-Range` até o fim do arquivo, e o AVFoundation aborta.
- Filmes e episódios não estão na playlist live; a allowlist anti-SSRF do proxy
  consulta o catálogo VOD publicado (`VodCatalog.has_url`). URL fora dos dois
  recebe 403 com `errorCode: "not_in_catalog"`.
- Também possui timeout de startup para evitar spinner infinito.

## Por que `loadeddata` é o sinal de sucesso

Eventos como `MANIFEST_PARSED`, `loadedmetadata`, `canplay` ou `playing` podem acontecer antes de haver frame renderizável, especialmente em HLS live com codecs problemáticos. O app marca o stream como reproduzindo apenas em `loadeddata`, reduzindo falsos positivos que viravam tela preta.

## Casos reais cobertos

### XSports

A fonte aparenta ser HLS (`.m3u8`), mas redireciona para MPEG-TS contínuo (`.ts`).

Correções relevantes:

- probe com `net.request`, que observa redirects e retorna `finalUrl`;
- renderer respeita `finalUrl` e troca o tipo efetivo para MPEG-TS;
- proxy `iptv://stream` não bufferiza streams TS infinitos.

### Cazé TV FHD

A fonte é HLS com HEVC/H.265. Em Linux/Wayland, desabilitar GPU no Electron degrada ou quebra o pipeline de vídeo.

Correções relevantes:

- não usar `--disable-gpu`;
- manter apenas switches de Vulkan/Wayland necessários (`disable-vulkan`, `disable-vulkan-surface`, `disable-gpu-memory-buffer-video-frames`) para evitar regressões de inicialização sem sacrificar o decode de vídeo.

### Band Sports (1080p)

A fonte HLS usa vídeo H.264 1080p com áudio MP2 em segmentos TS. `mpv` toca, mas Chromium/hls.js/mpegts.js não estabilizam esse áudio no pipeline MSE.

Correções relevantes:

- timeout por ausência de `loadeddata` no caminho HLS;
- fallback HLS→TS para fontes compatíveis com `mpegts.js`;
- fallback final via `ffmpeg` para MP4 fragmentado, copiando H.264 e convertendo MP2→AAC;
- saída final validada no Electron como `loadeddata`, `canplay`, `playing`, `videoWidth=1920`, `videoHeight=1080`.

## Protocolo `iptv://stream`

| Modo | URL | Saída | Uso |
| --- | --- | --- | --- |
| padrão | `iptv://stream?url=<encoded>` | upstream ou manifest reescrito | Proxy geral, HLS rewriter, TS direto. |
| `hls-ts` | `iptv://stream?mode=hls-ts&url=<encoded>` | `video/mp2t` | Concatena segmentos HLS TS para `mpegts.js`. |
| `hls-transcode` | `iptv://stream?mode=hls-transcode&url=<encoded>` | `video/mp4` fragmentado | Fallback com `ffmpeg` para áudio incompatível (MP2→AAC). |

Todas as URLs upstream passam por `safeHttpUrl`, aceitando apenas `http:` e `https:`.

## Headers específicos da fonte

O parser aceita EXTVLCOPT/KODIPROP e a anotação Kodi `URL|User-Agent=...&Referer=...`.
A anotação é convertida para metadata M3U, mantendo a URL limpa. O validador,
o catálogo VOD SQLite (schema 2) e os canais live compartilham a allowlist
User-Agent, Referer, Origin e Cookie; valores de controle e headers de transporte
como Host/Connection/Content-Length não são aceitos. Catálogos schema 1 continuam
legíveis com `headers: {}`.

O renderer envia `Channel.headers` para `streamProbe(url, headers)` pelo preload.
O main aplica os headers ao probe e retorna `playbackContext`, um token opaco
armazenado em memória. Proxy, Range, resolução de redirects, variantes HLS,
EXT-X-MEDIA, chaves e mapas de inicialização usam o mesmo contexto. Os links
reescritos têm `&context=<token>`, sem colocar cookies ou Referer no link.
Os contextos são isolados e limitados a 128 entradas com descarte da menos usada;
um token desconhecido retorna 403 para impedir reprodução com headers trocados.

No Chromium, Referer HTTPS→HTTP precisa de política explícita por requisição.
Redirects automáticos também descartam Cookie. O transporte usa `net.request`
com até oito redirects controlados, reaplicando os headers declarados, preservando
streaming e cancelamento. A URL final é conservada para resolver HLS relativo.

O relay HLS→TS, o probe de vídeo danificado, o transcode ffmpeg e o fallback mpv
recebem os mesmos headers. Para DASH com contexto, RequestModifier encaminha
as requisições pelo proxy enquanto o dash.js conserva a base HTTP real do MPD.
Os caminhos sem headers mantêm os defaults existentes. Este transporte é do
Electron; o proxy web/PWA não recebeu suporte a headers por item nesta mudança.

O snapshot publicado deve ser reconstruído pelo pipeline atualizado para incluir
metadata ausente nos bancos antigos; o cliente não inventa headers retroativamente.
A prova de integração fica em `apps/hub/e2e/playbackHeaders.spec.ts`: origem HTTP
local protegida, IPC/protocolo Electron reais, redirect, HLS/chaves/segmentos,
Range 206 e fallbacks TS/ffmpeg. Nenhum header substitui credenciais ou sessões
que o provedor exige, nem corrige domínio que não resolve.

## Avisos de inicialização no Linux

Dois avisos aparecem em toda sessão Wayland e são externos ao projeto. Ambos
ficam documentados aqui em vez de filtrados: um filtro esconderia também o
aviso novo que substituísse cada um deles.

| Aviso | Origem | Por que não é corrigível aqui |
| --- | --- | --- |
| `Fontconfig warning: ... cache files were generated by a newer version (0x2012001) ... (current version: 0x2011001)` | Fontconfig embutido no Electron é anterior ao do sistema (2.18.x contra 2.17.x) e lê o cache do host | Some quando o Electron subir o bundle; regenerar o cache do sistema só o reescreveria no formato novo |
| `ERROR:...wayland_surface_factory.cc:252] '--ozone-platform=wayland' is not compatible with Vulkan` | Chromium registra o aviso ao enumerar as implementações ANGLE, entre elas `angle=vulkan` | Persiste com `--disable-vulkan` e `--disable-features=Vulkan`; só desaparece com `--ozone-platform=x11`, que degrada o decode de vídeo em Wayland |

O segundo é log, não falha: nenhum erro de `gl_factory` o segue, o processo GPU
inicia com ANGLE/OpenGL (`--use-angle=gl`) e o decode HEVC continua acelerado.

## Dependências operacionais

- `ffmpeg` precisa estar disponível para o fallback `hls-transcode`.
- `mpv` continua sendo fallback externo/manual quando a fonte exige comportamento fora do Chromium.
- O app procura `ffmpeg`/`mpv` em caminhos padrão e depois via `which`.

## Validação recomendada

Dentro de `apps/hub/`:

```bash
npm run typecheck
npm run test:unit
npm run build
```

Smoke do launcher a partir da raiz:

```bash
streamworks desktop
```

Para investigar um stream específico:

```bash
ffprobe -hide_banner -show_entries stream=index,codec_name,codec_type,width,height,sample_rate,channels -of json '<url>'
```

Para validar o fallback de transcode do Band Sports manualmente:

```bash
ffmpeg -hide_banner -loglevel warning \
  -i 'http://143.14.178.40:7777/Band_Sports_HD/index.m3u8' \
  -map 0:v:0 -map '0:a:0?' -c:v copy -c:a aac -b:a 128k \
  -movflags frag_keyframe+empty_moov+default_base_moof -f mp4 - \
  | dd bs=1024 count=32 status=none
```

A saída deve começar com um box MP4 (`ftyp...`).
