# Playback no app Electron/React

Este documento descreve a arquitetura de reprodução do app desktop (`streamworks desktop`), com foco nos fallbacks usados para fontes IPTV live que funcionam no `mpv`, mas podem falhar no Chromium/Electron.

O player nativo só confirma a inicialização em `loadeddata`/`canplay`.
`loadedmetadata` pode vir imediatamente antes de um erro de demux; o listener
de erro permanece ativo durante toda a carga e é removido ao trocar de canal.
Canal live que abriu e parou antes de 10 s de vídeo contínuo (fim inesperado, ou
sem avanço de `currentTime` por 8 s em HLS e DASH diretos e 12 s com relay ou
FFmpeg) passa ao próximo caminho da mesma fonte (relay, `mpegts.js` ou
normalização FFmpeg) e só depois troca de fonte. Os 12 s cobrem as seis
reconexões do relay (~10 s de espera somada). Quem já estava no ar segue
[outra regra](#queda-de-um-canal-que-já-estava-no-ar). Pausa, seek e VOD ficam fora dessa
detecção; ter HTTP 200 ou metadados não comprova reprodução contínua.

Painéis Xtream encerram a conexão live com EOF limpo após poucos segundos
(medido em 2026-10-15: `149.102.252.201` fechou 4 de 4 conexões entre 2 e 13 s
e aceitou reabrir na hora). A causa é o limite de conexões da conta: o
`player_api.php` do mesmo painel informou `max_connections` 3 com
`active_cons` 8 (credencial compartilhada por outros clientes). Do egress do
`pipeline-runner`, três conexões TS isoladas terminaram em 2,3–3,1 s, enquanto o
`.m3u8` do mesmo canal rendeu 90 s seguidos (23 segmentos, nenhuma falha). Por
isso o caminho preferido é o HLS da própria origem; religar o TS é remendo,
porque cada reabertura reenvia ~20 s de cache e repete timestamps. Repassado ao `<video>`, esse EOF virava `ended`, e
o play seguinte recomeçava do início do buffer. O proxy `iptv://stream` agora
reabre a origem e mantém a resposta ao player aberta (`liveRelay.ts`) quando a
resposta é TS/octet-stream sem `Content-Length` e sem `Range`; desiste após seis
reaberturas seguidas sem nenhum byte. Os dois relays (Electron e
`/hls-proxy?live=1`) entregam só pacotes TS inteiros: procuram três sync bytes
`0x47` seguidos em qualquer deslocamento e descartam a cauda cortada antes da
próxima conexão. O demuxer do `mpegts.js` procura o sync uma única vez; sem esse
alinhamento um corte no meio do pacote congelava o vídeo. Sem sync em 64 KiB a
resposta não é TS e passa sem alinhamento. O relay HLS→TS tolera falhas transitórias
de playlist e segmento, e o ffmpeg do transcode usa `-reconnect` (com
`-reconnect_streamed` e `-reconnect_at_eof` só em MPEG-TS). O buraco curto que a reconexão deixa no
buffer MSE é saltado pelo monitor de live no renderer.

## Queda de um canal que já estava no ar

Regra única no Hub (desktop, web, PWA) e no Android, para HLS, DASH, MPEG-TS e
player nativo. A lógica pura fica em `lib/liveRecovery.ts` e em
`LiveRecovery.kt`.

1. **Reabrir o que tocava.** Fim da transmissão, erro ou travamento reabre a
   mesma fonte pelo mesmo caminho, com esperas de 0, 0,5, 1,5 e 3 s. Origem que
   reinicia volta em segundos; descer para o relay ou o FFmpeg demora mais e
   deixa o canal preso num caminho pior. Vale para quem tocou 10 s seguidos no
   Hub e em qualquer canal que já mostrou vídeo no Android.
2. **Trocar de fonte.** Com outra fonte no card, troca depois de três
   tentativas ou 8 s de imagem parada. Prefere a mesma qualidade, depois a
   melhor da mesma edição, depois outra edição. A fonte que caiu descansa 60 s.
   Uma travada só se confirma depois de 8 s (12 s com relay ou FFmpeg) e ainda
   garante duas tentativas de 5 s: origem muda leva cerca de 20 s para trocar.
   Pelo FFmpeg é uma tentativa só, de 12 s, e a troca leva de 25 a 28 s.
   No Android vale também com a tela apagada ou o app em segundo plano.
3. **Dar a volta na lista.** Com todas caídas, tenta a que caiu há mais tempo a
   cada 5 s, sem tela de erro, por até 10 min.
   No stream de link que vence (portal Stalker), a volta ao ar refaz a carga
   com um link novo, e cada caminho de reserva usado depois do ar troca o
   endereço antes de abrir. Os outros streams não passam por essa troca.
4. **Sem rede**, espera a rede voltar sem gastar tentativa nem prazo.
5. **Pausado**, espera o play. O canal que cai durante a pausa não volta a tocar
   sozinho, e a pausa durante a reabertura também vale.

Só vídeo estável renova o prazo de 10 min. A fonte que mostra um quadro e cai
não prende o canal em reconexão sem fim. No DASH, o manifesto aberto não conta
como canal no ar: vale o primeiro quadro. Com o Cast ativo a recuperação é do
receptor.

Canal que nunca abriu mantém o fluxo antigo: os caminhos da mesma fonte e, na
falha, a próxima fonte ou a tela de erro.

Detalhes que não são óbvios:

- **Lista encerrada não é tocada de novo.** Uma fonte que era ao vivo e volta com
  `#EXT-X-ENDLIST` continua encerrada na origem. Abri-la repetiria os últimos
  segundos a cada tentativa. Lista que sempre teve fim (canal em laço) reabre do
  começo, e arquivo de 10 min ou mais pode terminar: é programa gravado, e erro
  nele segue o fluxo antigo.
- **O FFmpeg esconde o fim da lista.** A saída dele parece ao vivo mesmo com a
  origem encerrada ou com um programa gravado. Nesse caminho o Hub lê a lista da
  origem: gravado termina, e canal encerrado só reabre quando ela volta a ser ao
  vivo.
- **Imagem parada com a origem recusando** (HLS no Hub) vira queda em 2 s, não
  nos 8 s de um travamento sem explicação. Com relay ou FFmpeg o prazo é 12 s.
- **Atraso.** Reabrir já começa na borda. Travada curta soma atraso: o `hls.js`,
  o `dash.js` e o Android gastam o excesso com até 1,05x, e o player da Apple e o
  Android saltam para a borda depois da travada. Pausa e salto de quem assiste
  não são corrigidos.
- **Janela oculta no Electron.** O Chromium pausa vídeo mudo fora da tela e dá
  play na volta. O `hls.js` e o `mpegts.js` voltam à borda. A saída do FFmpeg é
  um MP4 contínuo, sem trecho à frente para saltar, e somaria o tempo fora ao
  atraso. No canal convertido o Hub troca o mudo por volume zero enquanto a
  janela está oculta: o silêncio é o mesmo e o Chromium não pausa. Na volta, o
  mudo e o volume de antes são repostos, a não ser que o volume tenha subido com
  a janela oculta: essa escolha fica. Só a pausa que chega até 1 s depois de a
  janela sair é do Chromium; uma pausa posterior (tecla de mídia) vale.
- **mpv**: o ao vivo abre com `loop-playlist=inf`. `force` repete sem pausa
  contra uma origem que recusa.
- **FFmpeg e `reconnect_streamed`**: em lista HLS sem `Content-Length`, o FFmpeg
  toma o fim da lista por queda e a pede de novo sem pausa. Medido em
  2026-12-25: cerca de 14 mil pedidos em 6 s, no 7.1 com resposta encerrada pela
  conexão e no 9.1 também com `chunked`. Por isso a opção só entra em MPEG-TS.
- **FFmpeg e `reconnect_at_eof`**: o MPEG-TS ao vivo que fecha é reaberto sem
  pausa. O painel que responde com um clipe curto ("canal fora do ar") recebeu
  2.387 pedidos em 10 s, medidos em 2026-12-27 com um clipe de 10 s. Com
  `-readrate 4` foram 5. O servidor e o Electron passam a opção quando o FFmpeg
  a tem (5.0 em diante); no 4.4 o comportamento é o antigo.

Medição de 2026-12-25 contra a origem sintética `apps/hub/e2e/liveOrigin.ts`
(segmentos de 1 s; o canal fica 5 a 6 s fora do ar):

| Queda | Hub web | Android (Moto G7) |
| --- | --- | --- |
| HLS encerrado (`ENDLIST`), volta após a origem | 3,1 s (antes: não voltava em 40 s) | 2,9 s |
| HLS recusado (503), volta após a origem | 2,2 s | 3,8 s |
| MPEG-TS fechado, volta após a origem | 2,8 s | 2,8 s |
| MPEG-TS mudo, volta após a origem | 6,8 s | 2,4 s |
| Fonte morta, outra fonte no ar | 4,1 s | 3,4 s |
| Fonte morta com o app em segundo plano, outra fonte no ar | — | 4,1 s |

O teste do Hub é `e2e/liveRecovery.spec.ts`; o do Android é
`LiveRecoveryDeviceTest`, com `LiveRecoveryBackgroundTest` no mesmo arquivo, que
rodam com o argumento `liveOrigin`.

## Reprodução web e continuidade ao vivo

Para URLs de painel no formato `/[live/]usuario/senha/id.ts`, o probe (web em
`/api/probe`, desktop no IPC `stream:probe`, Android no `PlaybackController`)
testa o mesmo endereço com `.m3u8`, na mesma origem e com os mesmos parâmetros,
sem o `Range` do probe TS e com timeout de 3 s. Um painel sem HLS fica
lembrado por 30 min por host, então só o primeiro canal dele paga a tentativa.
Se o HLS negociado falhar no player, ele volta ao TS original da mesma fonte
antes de qualquer normalização ou troca de fonte. Só
seleciona esse caminho após ler até 8 KiB e verificar um manifesto HLS real.
Devolve `playbackUrl` com a URL canônica (sem fixar tokens de redirects) e
autoriza esse endereço no relay; o catálogo publicado continua intacto.
O endereço negociado guarda vínculo com a URL original: continua autorizado
após publicação de outro snapshot que mantenha o canal e é revogado quando o
canal sai do catálogo. A atualização da lista não exige interromper o player.
Falha/timeout/manifesto inválido preserva o TS original. Nas duas origens ESPN
testadas, essa negociação obteve HLS genuíno: o Chrome usa `hls.js` diretamente,
sem FFmpeg nem concatenação manual de respostas TS encerradas pelo painel.

### Transporte da PWA

Depois do probe do catálogo, a PWA tenta HLS, MPEG-TS, rádio e WebM direto
por HTTPS sem cabeçalhos de origem. HTTP fica no servidor mesmo numa página
HTTP para não enviar caminhos e tokens em claro pela rede local do aparelho.
O DASH já usava a origem como base dos segmentos e conserva HTTP em página
HTTP. Em página HTTPS com MPD HTTP, com cabeçalhos ou com proxy obrigatório,
o servidor lê o DASH aberto via FFmpeg. O proxy não reescreve MPD e as chaves
ClearKey só funcionam no cliente, então esse caso restrito falha sem contato
direto. O Electron conserva o protocolo próprio.

Erro de rede ou CORS, inclusive em variante, segmento ou chave, reinicia o
HLS inteiro pelo `/hls-proxy`. O TS repete pelo relay. A troca de transporte
não consome tentativa da recuperação ao vivo. O cache em memória guarda
apenas recusas por origem (esquema, host e porta) e tipo de acesso, por cinco
minutos, até 128 entradas. Sucesso continua direto sem pedido de teste.
Logos HTTPS tentam a origem, depois `/api/logo-proxy` e só então o próximo
candidato. O service worker ignora outras origens e só grava respostas
`basic` bem-sucedidas.

A origem vê o IP do aparelho. O Hub solicita `no-referrer` nas imagens, no
fetch e no MPEG-TS, e aplica a política ao documento para XHR e vídeo nativo.
Para manter esses pedidos no servidor, defina
`localStorage.setItem('iptv_force_proxy', '1')` na origem da PWA e recarregue.
Para voltar ao automático, remova a chave e recarregue.

No navegador, MPEG-TS também tenta `mpegts.js` antes do FFmpeg. A biblioteca
transmuxa os pacotes em MP4 para o MediaSource do navegador, sem recodificar
vídeo/áudio nem esperar a criação de segmentos HLS. Se não houver suporte MSE
ou o decode falhar, permanece o fallback `/stream-transcode`, consumido por
`hls.js`/MSE onde há suporte e pelo HLS nativo no Safari/iOS. Um live que termina ou deixa de avançar também pode
acionar esse fallback, antes de abandonar a fonte.

Na web, cada montagem do player gera um `clientId` aleatório de 128 bits
em memória. Ele acompanha os pedidos a `/stream-transcode`, inclusive
`metadata=1` e `startMs` no VOD. Ao trocar de canal, o servidor pode
encerrar a conversão anterior desse player sem interromper outra aba.

Na abertura do manifesto de transcode, o player desativa as repetições
automáticas do hls.js e lê o JSON de erro pelo XHR. Com HTTP 504 e
`segment_timeout`, a sessão segue viva. O player pede o mesmo manifesto
mais uma vez sem consumir tentativa da recuperação ao vivo. Um segundo
timeout desse tipo ou HTTP 502 com `ffmpeg_start`, `ffmpeg_exit` ou
`session_closed` aciona a troca de fonte. Erros sem esse diagnóstico
mantêm os fallbacks de reprodução.

O HLS nativo do Safari só informa o erro de mídia ao elemento `<video>`.
Ele não entrega o status HTTP nem o corpo da resposta ao player. Na
primeira abertura do ao vivo convertido, o player repete uma vez se o
prazo local de 25 s vencer antes de o vídeo ficar pronto. Um evento
`error` segue para o fallback sem presumir que a sessão está viva.

O relay TS usa `/hls-proxy?url=...&live=1`: o backend entrega os bytes assim
que chegam (`read1`), com timeout de leitura de até 8 s. Em TS sem tamanho,
sem Range e HTTP 200, EOF/queda reabre a URL original mantendo a resposta ao
player aberta. Pacotes TS de 188/192/204 bytes são repassados inteiros; a cauda
incompleta de uma conexão cortada é descartada antes de anexar a próxima, para
não deslocar o sync do demuxer. São até seis tentativas consecutivas sem dados, com espera
crescente limitada a 3 s; receber bytes zera o contador. VOD, segmentos finitos
e requisições Range não são reabertos como live. Pausar não interrompe o
download (`lazyLoad: false`); o buffer antigo é descartado automaticamente. Se a
origem mandar mais de 6 s de cache no primeiro carregamento, o live começa a 3 s
da borda disponível, sem aplicar seek inicial a filmes ou episódios.
Durante o live, o controle de latência só salta quando o buffer à frente passa
de 8 s e conserva 3 s de margem; evita acumular o cache reenviado pela origem
sem usar a borda agressiva de 0,5 s. VOD não usa esse controle.

Na ESPN FHD, reconexões também repetiram ~20 s de timestamps. O caminho TS
direto descartou áudio sobreposto, mas em teste prolongado sua timeline saltou
~2^32 ms e terminou. Um flood de sobreposições DTS agora aciona a normalização
da mesma fonte antes dessa corrupção, mesmo se o aviso visual foi dispensado.
Desktop e web usam a mesma latência no `hls.js`: três segmentos da borda e, acima
de seis, correção suave de velocidade limitada a 1,05x. O alvo fixo de 6 s
ficava dentro de um único segmento de 5–10 s e provocava rebuffer. O buffer local não é o atraso do evento.

O fallback FFmpeg web também reconecta. `reconnect_streamed` e `reconnect_at_eof`
ficam fora de entradas HLS, pois o fim de cada lista e segmento é normal. Se o processo terminar, a sessão live
reutiliza comando, diretório e playlist com `append_list`, preservando os números
dos segmentos e sinalizando descontinuidade, sem refazer probes de codecs. Como cada reload da playlist pode reiniciar o
processo, os reinícios têm backoff (1, 2, 4… até 30 s) e limite de seis
seguidos; um live que tocou mais de 60 s recupera o crédito. Esgotado o limite,
a playlist para de crescer e o monitor de live do player muda de caminho.
O stderr é drenado e tem URLs ocultadas; só as últimas oito mensagens ficam
em memória. O nome "transcode" do endpoint é histórico: H.264/AAC saudável é
copiado (remux); só codecs incompatíveis ou vídeo detectado como danificado
exigem recodificação.

| Entrada | Significado | Tratamento |
| --- | --- | --- |
| MPEG-TS (`.ts`, `.m2ts`, `.mpegts`) | Pacotes contínuos de áudio/vídeo, comuns em TV ao vivo | `mpegts.js`/MSE; fallback FFmpeg/HLS |
| HLS (`.m3u8`, `.m3u`) | Playlist HTTP que aponta para segmentos TS ou MP4 | `hls.js` direto; web pode normalizar em FFmpeg/HLS e usar fallback nativo; desktop também tem relay HLS→TS |
| DASH (`.mpd`) | Manifest HTTP com segmentos e qualidades adaptativas | `dash.js`, depois proxy; DRM exige suporte/licença próprios |
| MP4/M4V, WebM, MOV, MKV, AVI, MPG/MPEG, 3GP | Arquivos progressivos; nem todo codec/container é nativo no navegador | Desktop: vídeo nativo; web: nativo quando elegível ou FFmpeg/HLS EVENT para evitar Range na origem |
| RTMP / RTSP | Protocolos de streaming que o navegador não abre diretamente | Player externo `mpv` |
| Sem extensão / desconhecida | A URL não revela o formato | Probe HTTP refina por Content-Type/redirect; conserva os fallbacks existentes |

H.264/H.265 são codecs de vídeo e AAC/MP2 são codecs de áudio; não são protocolos.
MP4/TS são containers. HLS e DASH organizam o transporte em segmentos, portanto
adicionam uma janela de buffer; TS contínuo elimina essa etapa, mas a origem
ainda pode entregar uma transmissão já atrasada. Buffer local não mede o atraso
em relação ao evento real. Cinco minutos sem erro demonstram continuidade nessa
janela, não garantem disponibilidade infinita do provedor.

No web, o `hls.js` confere em `BUFFER_CODECS` se o navegador decodifica as
faixas encontradas (`MediaSource.isTypeSupported`). HEVC sem decoder (Chrome no
Linux) passa direto à normalização em H.264, sem esperar o timeout de 8 s:
no SporTV FHD (HEVC 1080p) o primeiro frame caiu de 12 s para 4 s. O Electron
decodifica HEVC por hardware e não chega a esse fallback.

O `hls.js` pula sem erro a faixa MPEG-TS de um tipo que não conhece: o canal em
MPEG-2, MPEG-4 parte 2 ou VC-1 tocava só o som, e o canal com áudio LATM, DTS ou
AC-3 sem decoder ficava mudo. `hlsJsDropsTrack` lê a PMT do primeiro segmento e
manda o canal à conversão, na web e no Electron. Basta uma faixa legível de cada
lado: com AAC e AC-3, toca o AAC.

No servidor, a sondagem de codecs desiste aos 12 s. Origem mais lenta que isso
era copiada sem conferir e podia terminar em tela preta ou muda. Agora o
primeiro segmento copiado às cegas é conferido em disco, em cerca de 100 ms, e a
sessão recomeça com a conversão certa se o navegador não o decodifica.

`apps/hub/e2e/playbackFallbacks.spec.ts` exercita cada desvio da web e do
Electron com o `control_room_server.py` real e uma origem sintética. O HLS nativo
da Apple, o Android e o `mpv` não entram nele.

## Android

O cliente nativo segue a mesma ordem sem depender do backend. Live Xtream
`.ts` sem headers privados abre primeiro o `.m3u8` equivalente no
`HlsMediaSource`; erro nesse caminho volta ao TS publicado sem mostrar falha.
Canal que cai depois de tocar, em qualquer formato, segue a regra de
[queda de um canal que já estava no ar](#queda-de-um-canal-que-já-estava-no-ar),
inclusive com só o áudio em segundo plano, e `BEHIND_LIVE_WINDOW` volta para a
borda do live. Recargas da playlist HLS usam a URL pedida, não o destino do redirect
(`OriginalUriDataSource`): o painel redireciona o `.m3u8` para um endereço com
token que devolve `404` assim que outra sessão da conta abre, e o Media3
recarregava por esse token, caindo no TS. O `/hls-proxy` do Hub já recarregava
pela URL original. O fallback
de decoder do Media3 fica ligado: decoder que falha ao iniciar passa ao próximo,
inclusive o de software.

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
   - o main process roda `ffmpeg`, copia o vídeo em H.264, VP9 ou AV1, recodifica
     os outros e transcodifica o áudio para AAC;
   - a saída é MP4 fragmentado (`video/mp4`) consumido pelo `<video>` nativo do Chromium.

#### HEVC no iPhone e no iPad

O player HLS da Apple só mostra HEVC em fMP4 com a tag `hvc1`. HEVC em
segmentos MPEG-TS, ou anunciado como `hev1`, toca só o áudio e o `<video>` não
emite erro: `loadeddata` chega e `videoHeight` traz a resolução do manifesto.
Recodificar para H.264 não serve de saída no host de publicação (1080p rodou a
0,42x do tempo real); copiar o HEVC para fMP4 custa quase nada (23x).

No navegador (PWA), o caminho é:

1. Antes do HLS nativo, `lib/hlsCodecs.ts` lê o manifesto direto quando
elegível. Sem CORS, repete só a sondagem pelo `/hls-proxy` no mesmo prazo.
O vídeo nativo continua sem `crossorigin`, com áudio do próprio elemento
e legendas externas servidas pelo Hub. Isso não libera captura de quadros
em canvas nem extração de áudio entre origens. Erro do vídeo repete no
nativo pelo proxy antes do hls.js.
   Com `CODECS` no mestre: só variantes HEVC, `hev1` vai direto ao servidor;
   `hvc1` segue no nativo apenas se a variante tiver `#EXT-X-MAP` (fMP4); com
   variante H.264 o nativo escolhe sozinho. Sem `CODECS` (playlist de mídia
   direta, comum em listas IPTV, ou mestre que não declara), o Hub lê os
   primeiros 64 KiB do primeiro segmento e tira os tipos de fluxo da PMT do
   MPEG-TS: HEVC, MPEG-1/2, MPEG-4 parte 2 ou VC-1 sem H.264 vão ao servidor.
   Em fMP4, `hev1` no `EXT-X-MAP` também vai. Erro de rede, segmento cifrado
   ou prazo total de 4 s mantêm o nativo.
2. O cliente que decodifica HEVC manda `hevc=1` em `/stream-transcode`
   (`canPlayHevc()`: `canPlayType` no iPhone/iPad; fora da Apple também o
   `MediaSource`). Com origem HEVC, o FFmpeg usa `-c:v copy -tag:v hvc1` e
3. Última defesa, para o que a leitura do codec não pega. Depois do `loadeddata` do player
   `/stream-seg` (`i=init` é o cabeçalho). Vale para o ao vivo e para filme
   (`vod=1`). Sem `hevc=1`, ou com origem que não é HEVC, nada muda: H.264 em
   MPEG-TS. Cada formato tem a própria sessão por origem.
3. Playlist de mídia não declara codec. Depois do `loadeddata` do player
   nativo, `watchNativePicture` confere os quadros decodificados
   (`getVideoPlaybackQuality`): tempo avançando 4 s, faixa de vídeo presente e
   zero quadros levam à normalização do servidor. O vigia só age no aparelho em
   que o contador já passou de zero uma vez (`iptv_native_frame_counter` no
   `localStorage`); sem isso, um navegador com contador quebrado mandaria todo
   canal ao servidor. Rádio (`videoHeight` 0) não dispara.

### MPEG-TS direto (`.ts`, `.m2ts` ou redirect para `.ts`)

- O renderer usa `mpegts.js` com `iptv://stream?url=...`.
- O proxy não chama `arrayBuffer()` em streams binários infinitos; ele lê só o primeiro chunk para sniff e continua repassando o corpo como stream.

### Carregamento de HLS e DASH

No build do Hub, os módulos ESM minificados de HLS e DASH saem como arquivos
locais com hash. Cada motor é importado na primeira tentativa que o exige.
O build verifica os limites de 195.000 e 255.000 bytes com gzip, respectivamente.
O tamanho em disco é maior. O teste `e2e/audioVideo.spec.ts` verifica a carga
sob demanda e a decodificação das trilhas com mídia sintética.

### DASH (`.mpd`)

- O renderer tenta a URL direta primeiro.
- Se falhar, tenta o proxy `iptv://stream`.
- Se o MPD usa DRM/Widevine sem licença, o app informa que o player embutido não consegue reproduzir.

### Vídeo progressivo

Na conversão de VOD, a barra usa o tempo absoluto do título. Quando o destino
fica fora da janela disponível, o player pede outra sessão a partir da posição
desejada (`startMs`). O relógio do novo trecho começa perto de zero. Somar o
deslocamento ao salvar o progresso evita retomar no ponto errado. A duração
completa depende dos metadados da origem.

### Faixa de áudio

O botão "Faixa de áudio" aparece quando há mais de uma. A lista e a troca vêm
de lugares diferentes (`lib/audioTracks.ts`):

- **HLS e DASH:** do `hls.js` e do `dash.js`, sem reabrir a fonte.
- **Safari nativo:** de `video.audioTracks`. Chromium e Firefox não expõem essa
  lista.
- **Filme convertido:** `metadata=1` devolve `duration` e `audio` (língua e nome
  de cada faixa), e `audio=N` escolhe a que o FFmpeg leva. A troca reabre a
  conversão no ponto atual, com `startMs`, em outra sessão. Vale no servidor e
  no `iptv://` do Electron.
- **MP4 que o navegador toca direto:** o navegador não diz quantas faixas há.
  O player só pergunta quando o menu é aberto, porque a pergunta usa outra
  conexão e algumas origens aceitam uma só. Escolher outra faixa passa o filme
  para a conversão.

A última língua escolhida vale para o próximo título que a tiver. Um
transporte MPEG-TS contínuo com duas faixas de áudio continua na primeira.

- No Electron, o renderer usa o `<video>` nativo com URL proxied (`iptv://stream`,
  com `Range`).
- Na PWA fora do Safari, MP4/M4V HTTPS elegível tenta o player nativo e
depois o proxy antes da conversão. No Safari e nos demais caminhos que
exigem conversão, o renderer usa `/stream-transcode?vod=1`. O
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

#### Troca de fonte em filmes e episódios

O título do Cinema leva ao player todas as fontes. A ordem inicial é a do servidor, com
as validadas antes das incertas, dublado antes de legendado, e a segunda sempre de
outro servidor quando existe. Quando uma falha, entra a seguinte, no ponto em
que o filme estava. Regras:

- O progresso é do título, não da fonte (`progress_key` no Hub,
  `progressAliases` no Android). Recentes guardam uma entrada por título. O id
  do título é o da melhor fonte e muda com ela, então o registro leva também
  até seis das outras fontes, a que tocou na frente (`source_ids`), e vale o
  mais recente entre os que têm uma fonte em comum. No Hub, quem liga o título
  ao registro é o App ao abrir o player, qualquer que seja a tela de origem.
- Vídeo de menos de dez minutos e com menos da metade da duração já salva é
  outro (aviso de "fora do ar", trailer): não apaga nem move o ponto do filme.
  Acima disso, a duração nova vale, porque a salva pode ser a errada.
- A troca automática de fonte não conta como escolha: o filme que a pessoa
  pediu enquanto isso continua abrindo.
- No Android, a última fonte local cuja posição avançou durante a reprodução
  vem primeiro por até 30 dias. Abrir, retomar ou avançar manualmente não
  basta. Falhas com conexão validada pelo Android vão para o fim por seis horas, tempo para
  evitar repetições na mesma sessão e tentar de novo no dia seguinte.
  A ordem relativa do servidor é preservada em cada faixa. Voltar a tocar
  limpa a falha. O aparelho guarda até 256 pares de hashes de título e URL
  com horário, separados do progresso. A escolha manual continua disponível.
- No Hub, um título salvo (recentes, Minha lista, Continuar assistindo) consulta
  `/api/vod/sources` antes de tocar, porque a URL guardada pode ter morrido.
  Sem resposta em 2,5 s, toca a guardada. Se outro título for aberto nesse
  meio-tempo, a resposta atrasada é descartada. No Android, a consulta
  ocorre em paralelo à abertura, salvo quando a fonte guardada falhou
  recentemente ou outra tocou depois. Nesses casos, o Android também
  espera até 2,5 s antes de escolher a fonte.
- Arquivo removido costuma virar uma página HTML com HTTP 200. No Hub, se a
  sonda responde `text/html` e ainda há outra fonte, o player passa para ela
  sem esperar o timeout. Na última fonte ele tenta mesmo assim, porque o
  servidor pode só rotular mal.
- Playlist HLS servida como `.txt` ou `text/plain` é HLS: o Hub confere o
  `#EXTM3U` no corpo e o Android trata a extensão como HLS.
- São no máximo três trocas automáticas por filme, no Hub e no Android; a
  lista de fontes do player alcança as demais. Se todas já estavam marcadas
  como falhas ao abrir, o Android percorre a lista inteira uma vez.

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
