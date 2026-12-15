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
- Celular deitado: a barra de título some (`--titlebar-height` vale 0 na
  variante `squat`), e a biblioteca fica com a altura toda acima da barra de
  abas.
- No celular o menu não repete a marca, a busca nem Hub, Ao vivo e Cinema:
  eles estão na barra de título e na barra de abas. Fechado, o menu fica
  inerte (fora do leitor de tela e do Tab).
- Ao vivo (`#/live`): o que está no ar agora, lido do guia. Esportes abre a
  página com as transmissões em curso e as próximas 12 h; depois vêm as
  outras categorias. Os atalhos do topo e "Ver canais" levam à grade de cada
  categoria (`#/live/<categoria>`), inclusive "Em Destaque".
- Início: favoritos numa grade e assistidos recentemente numa fileira, e mais
  nada. "Continuar assistindo" (filme e série) fica no Cinema.
- No navegador e no PWA o menu mostra Estatísticas no lugar de Operações: o
  pipeline não roda ali. As outras abas de Operações seguem abrindo pelo
  link direto (`#/operations/history`); o menu completo é do app desktop.
- A interface não usa emoji: ícones são do `lucide-react` ou da marca, e país
  aparece como sigla ISO.

### Player no toque

- Em pé (largura até 1024 pt): vídeo 16:9 no topo; abaixo, título,
  programação, fontes, conexão e recarregar. Deitado, o vídeo ocupa a tela e
  essas informações ficam na gaveta.
- Um toque no vídeo mostra ou esconde os controles. Escondidos, eles não
  recebem toque.
- Pausar fica no centro. Em filme, os botões ao lado e dois toques seguidos
  num lado do vídeo pulam 10 s.
- No ao vivo, deslizar na vertical sobre o vídeo troca de canal (para cima,
  o próximo).
- "Outros canais", no fim do painel do canal, lista os vizinhos da tela que
  abriu o player (até 12, começando pelo próximo).

### Busca

- Um campo e três escopos: Ao vivo, Filmes e Séries. No Ao vivo cada linha é
  um card de canal, com as fontes agrupadas; filme toca direto; série abre a
  ficha no Cinema. "Carregar mais" traz a página seguinte (60 por vez).
- Com o teclado virtual aberto, a busca termina onde ele começa
  (`visualViewport`), para a lista não ficar atrás dele.
- O "buscar" do teclado virtual e o toque na lista recolhem o teclado; o
  canal só toca quando a pessoa toca num resultado.
- O campo não capitaliza nem corrige o texto, e tem botão de limpar.

### Conferência no simulador de iOS (2026-12-15)

Safari de um iPhone 17 Pro com iOS 27.2 simulado, contra um backend local
isolado (cópia dos dados; nada de produção). Não substitui o aparelho
físico: codecs, bateria e gestos reais continuam por conferir no iPhone e no
iPad.

| Verificação | Observado |
| --- | --- |
| Página "Ao vivo" | "No ar agora" com o relógio, atalhos de categoria, Esportes com a contagem, cards com canal, horário, barra de progresso e o próximo programa |
| Busca única | Um campo e três escopos (Ao vivo, Filmes, Séries); "espn" traz 9 canais com o termo destacado, 10 filmes e o estado vazio em Séries; o termo se mantém ao trocar de escopo |
| Player em pé | Vídeo no topo, selo "AO VIVO", cartão "Agora / A seguir" do guia e a lista de fontes com sigla de país; pausar e trocar de fonte funcionam |
| Mini-player | Barra acima das abas com miniatura, canal, programa atual, tocar e fechar |

![Página Ao vivo no Safari do iOS](../assets/screenshots/ios-sim-2026-12-15/ao-vivo.png)

![Mini-player acima das abas](../assets/screenshots/ios-sim-2026-12-15/mini-player.png)

Defeito achado e corrigido: com o teclado aberto, a página de baixo aparecia
entre o fim do painel da busca e o teclado. O painel era encolhido até o
teclado, e a barra de acessórios do teclado do iOS é translúcida. Agora o
painel cobre a tela e só a lista recua.

| Antes | Depois |
| --- | --- |
| ![Página de baixo vazando atrás da busca](../assets/screenshots/ios-sim-2026-12-15/busca-teclado-antes.png) | ![Lista de resultados atrás da barra do teclado](../assets/screenshots/ios-sim-2026-12-15/busca-teclado-depois.png) |

Visto e fica: na lista "Ao vivo", o card segue mostrando o programa que
acabou até a próxima atualização (o do player já tinha trocado); a busca de
filmes repete o mesmo título quando ele vem de duas fontes; e o botão de
minimizar ignora o toque dado logo depois de os controles aparecerem.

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
