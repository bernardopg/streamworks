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
- A barra inferior reserva espaço para o indicador do iPhone. Em Perfil,
  personalize os quatro atalhos ao lado do Menu. Fechado, o menu fica
  fora da navegação pelo teclado e pelo leitor de tela.
- Ao vivo (`#/live`): o que está no ar agora, lido do guia. Esportes abre a
  página com as transmissões em curso e as próximas 12 h; depois vêm as
  outras categorias. Os atalhos do topo e "Ver canais" levam à grade de cada
  categoria (`#/live/<categoria>`), inclusive "Em Destaque".
- Cinema privilegia os pôsteres nas fileiras compactas. Abra a ficha para
  consultar detalhes. A Biblioteca reúne Favoritos, Retomar, Minha lista e Histórico.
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

- Em Ao vivo, aparecem apenas canais e rádios das playlists ativas.
  Selecione Filmes, Séries, Animes, Doramas, Novelas, Novelinhas ou Desenhos
  para consultar o Cinema. Os resultados dos addons identificam a origem.
- Com o teclado virtual aberto, a busca termina onde ele começa
  (`visualViewport`), para a lista não ficar atrás dele.
- O "buscar" do teclado virtual e o toque na lista recolhem o teclado; o
  canal só toca quando a pessoa toca num resultado.
- O campo não capitaliza nem corrige o texto, e tem botão de limpar.

### Conferir no simulador de iOS

O simulador é o `ios-sim` da máquina de desenvolvimento (um iPhone com
Safari, sem macOS). O que ele precisa para aceitar toque está na
documentação da própria máquina; aqui fica o que é do StreamWorks.

1. **Backend local e isolado.** Copie `data/`, `playlists/` e `config/` da
   máquina de cálculo para um diretório fora do repositório, com `src/` e
   `apps/hub/out/` do checkout (cópia de verdade: o servidor não segue link
   simbólico para os arquivos do Hub), e apague de lá as preferências e os
   tokens de aparelho. Esvazie também `remote_playlist` em
   `config/gui_settings.json`: com ele, o backend local busca no servidor de
   produção o que faltar na cópia. Suba com
   `IPTV_CATALOG_AUTH_MODE=local-open python src/control_room_server.py --host 127.0.0.1 --port 9000`
   a partir desse diretório. Nunca a produção: tocar um canal grava um
   "assistido" nas preferências reais.
2. **Abrir.** `ios-sim open 'http://localhost:9000/app/#/live'`. O aparelho
   enxerga o `localhost` desta máquina. Depois de recompilar o Hub, copie o
   `out/` de novo e mude a query (`?v=2`) para o Safari não servir a versão
   antiga.
3. **Navegar.** Toque por coordenada (`ios-sim x tap X Y`, em pixels: pontos
   vezes 3); a barra de abas fica em y≈2244 e o vídeo do player em pé ocupa
   o topo. Texto com `ios-sim x type`. Deixe um segundo entre dois toques.
4. **Evidência.** `ios-sim shot arquivo.png 3` para a captura e
   `ios-sim record arquivo.mp4 12` para o que dura pouco (os controles do
   player somem em 3 s).
5. **Encerrar.** `ios-sim down`, pare o backend e apague a cópia dos dados.

O que conferir a cada mudança de interface do Hub: a página "Ao vivo", a
busca com o teclado aberto nos três escopos, o player em pé (pausar, trocar
de fonte) e o mini-player.

### Conferência no simulador de iOS (2026-12-29): app da Tela de Início

iPhone 17 Pro simulado, iOS 27.2, backend sintético e um MP4 de 10 minutos com
o segundo escrito na imagem. Fluxos 1, 5 e 8 do
[roteiro](device-flows.md).

| Verificação | Observado |
| --- | --- |
| Adicionar à Tela de Início | Nome "StreamWorks", ícone do app e "Abrir como app web" já ligado |
| Abrir pelo ícone | Tela cheia, sem barra do Safari, com as áreas seguras respeitadas |
| Filme pelo Cinema | Toca; o player avisa que PiP não existe no app da Tela de Início |
| Cerca de 20 s em segundo plano | Volta ao filme e segue tocando; saiu aos 19 s e voltou aos 35 s |
| Cerca de 70 s em segundo plano | O iOS descartou a página, e o app recomeçou no Início |
| "Continuar assistindo" depois disso | "Parou em 5:05", e o filme retoma dali; a saída foi aos 4:47 |

O filme andou de 16 a 18 s depois da saída, nas duas vezes, até o iOS suspender
o app. Por isso a retomada fica um pouco à frente do último quadro visto. O
simulador pode diferir do aparelho nesse ponto, que segue por conferir num
iPhone físico.

Ao abrir do zero, a tela fica branca antes do primeiro desenho: 5,7 s na
gravação, com a máquina carregada. Pôr fundo escuro direto no HTML não mudou o
tempo (5,3 s, uma medição de cada), então o branco vem de antes de a página ser
desenhada. O que resta é a imagem de abertura do iOS
(`apple-touch-startup-image`), uma por tamanho de tela. O simulador é muito mais
lento que um iPhone para abrir o WebKit; meça no aparelho antes de criá-las.

### Conferência no simulador de iOS (2026-12-27): voltar e segundo plano

iPhone 17 Pro simulado, iOS 27.2, backend sintético com 144 canais e a origem
contínua de `apps/hub/e2e/liveOrigin.ts`. Passos 6 e 8 do
[roteiro de fluxos](device-flows.md).

| Verificação | Observado |
| --- | --- |
| "Voltar" do Safari com o player aberto | Fecha o player; a lista rolada continua no mesmo card |
| "Avançar" depois de fechar | Fica na lista, sem reabrir nada |
| Canal tocando, 15 s em segundo plano | Volta a tocar sozinho em até 6 s, cerca de 5 s mais atrás do ao vivo |

Numa das aberturas, com a máquina ocupada, o canal demorou mais que o prazo do
gesto e o Safari mostrou o botão de tocar em vez de iniciar com som. O gesto de
arrastar da borda e o iPhone físico continuam por conferir.

### Conferência no simulador de iOS (2026-12-26): direto da origem

iPhone 17 Pro simulado, iOS 27.2, com o backend sintético dos testes
(`apps/hub/e2e/realBackend.ts`) e um HLS público de demonstração.

| Verificação | Observado |
| --- | --- |
| Canal com origem HTTPS | Toca em 720p; a conexão com a origem é do Safari, e o servidor não abre nenhuma |
| Canal com origem HTTP | Toca pelo proxy do servidor, como antes |
| Trocar de um para o outro no player em pé | Um toque, sem tela de erro |

A volta ao proxy quando a origem recusa o acesso direto só foi conferida nos
testes automáticos: o simulador precisaria de uma origem HTTPS válida que
bloqueasse o Safari.

### Conferência no simulador de iOS (2026-12-26): primeira abertura do ao vivo

Mesmo aparelho e backend, com dois canais MPEG-TS sintéticos contínuos.

| Verificação | Observado |
| --- | --- |
| Abrir o canal pela primeira vez | Toca sem recarregar; probe de 182 a 380 ms e primeiro segmento de 100 a 159 ms no servidor |
| Enquanto abre | "Conectando" e "Abrindo stream" até o tempo do vídeo andar; antes o selo dizia "Ao vivo" sobre a tela preta |
| Abrir pelo endereço, sem toque | O Safari bloqueia o som automático e o player mostra o botão de tocar |

O tempo total de abertura no simulador depende da carga da máquina (até 20 s
com ela ocupada) e não vale como medida do iPhone.

### Conferência no simulador de iOS (2026-12-25): canal que cai e volta

iPhone 17 Pro simulado, iOS 27.2, backend local e a origem sintética
`apps/hub/e2e/liveOrigin.ts`; nenhuma fonte real.

| Verificação | Observado |
| --- | --- |
| HLS no player da Apple, encerrado por 11 s | "Conectando" durante a queda, sem tela de erro; imagem de volta cerca de 3 s depois da origem |
| MPEG-TS pelo FFmpeg do servidor, 5 s fora | A imagem não para: o buffer cobre a queda |
| MPEG-TS pelo FFmpeg do servidor, 14 s fora | Último quadro na tela; volta cerca de 7 s depois da origem |

### Conferência no simulador de iOS (2026-12-24): um título, várias fontes

iPhone 17 Pro simulado, iOS 27.2, backend local isolado com uma cópia do
catálogo já agrupada. Duas fontes de um filme foram quebradas na cópia para
provar a troca automática.

| Verificação | Observado |
| --- | --- |
| Grade e busca do Cinema | Um card por filme; a busca que devolvia dezenas de cópias devolve 6 títulos |
| Estantes de séries | A série que aparecia em três cards (original, dublado e legendado) aparece em um |
| Ficha | "Assistir" e "Escolher a fonte (10)", que abre a lista das fontes |
| Player em pé | Toca, mostra as fontes na ordem do servidor e troca ao toque |
| Fontes mortas | Com 404 na primeira e página HTML na segunda, o player chegou sozinho à terceira |
| Filme salvo na Início | Abre com as fontes atuais do catálogo, não só com a URL guardada |

Defeitos achados e corrigidos na mesma entrega:

- A capa virava monograma ao trocar de fonte, porque o navegador não dispara
  `load` de novo para a mesma imagem.
- Cada fonte tentada virava uma entrada em "Assistidos recentemente".
- A página HTML com HTTP 200 segurava o player por cerca de 15 s.

### Conferência no simulador de iOS (2026-12-20): seções do Cinema

Mesmo aparelho simulado (iPhone 17 Pro, iOS 27.2) e mesmo arranjo: backend
local isolado, com cópia dos dados. Conferida a barra de seções do Cinema
(ADD-23), que é toque novo na PWA em pé.

| Verificação | Observado |
| --- | --- |
| Barra de seções | Cartão "Tudo" e os das seções com capas ao fundo, nome e contagem ("69 títulos · 5 fileiras"); cabe um cartão e meio na largura, o que mostra que a barra rola |
| Rolar de lado | O gesto leva ao cartão seguinte e para alinhado; 60 quadros por segundo, nenhum quadro perdido em 6 s de gravação |
| Escolher uma seção | O toque marca o cartão com a cor da seção, o título da página vira o nome dela e as fileiras dos addons passam a ser só as da seção |
| Seção só com séries | Em Doramas a aba Filmes some, fica "Séries", a busca vira "Buscar em séries" e o filtro de gênero sai |

Defeito achado e corrigido: no cartão escolhido as capas ficavam mais fortes
e o texto da contagem sumia sobre capa clara. O véu passou a escurecer a
metade de baixo do cartão, onde fica o texto.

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

Os três pontos anotados nessa conferência, revistos no mesmo dia:

- **Card de "Ao vivo" com o programa que acabou.** Corrigido: o cartão passa
  para o programa seguinte e a página pede a lista nova uma vez. Só nos
  testes; no simulador não houve troca de programa durante a conferência.
- **"Filme repetido" na busca.** Não era repetição: eram dois títulos que só
  diferem no fim ("[Card Preliminar]" e "[Card Principal]"), cortados na
  mesma largura. O título de filme e de série agora quebra em duas linhas.
- **Minimizar ignorando o toque rápido.** Não confirmado como defeito do
  app. No simulador o segundo de dois toques se perde com 0,6 s de intervalo
  e chega com 1,5 s, em qualquer botão. O Hub passou a declarar
  `touch-action: manipulation` (tira o zoom por toque duplo), o que não
  mudou o resultado no simulador. Falta um iPhone físico para decidir.

![Busca de filmes com o título em duas linhas](../assets/screenshots/ios-sim-2026-12-15/busca-filmes-titulo.png)

Tocar no campo de busca que já está em foco abre o menu de preenchimento
automático do iOS por cima da página. Não foi tratado.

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
web`. Ela **não** está publicada no host de publicação: o gateway expõe
apenas playlists, o dashboard operacional, a API do Hub sob o token da
playlist e as rotas dos aparelhos. Não existe `https://<host>/app`. Consulte
[Topologia de frontend](../architecture/overview.md#topologia-de-frontend).
