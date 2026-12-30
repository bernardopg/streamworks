# Changelog

Todas as mudanças relevantes deste projeto serão registradas aqui.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/)
e o projeto adota [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado

- Cliente experimental para Samsung TV com Tizen, navegação por controle remoto, canais, filmes, séries e favoritos. O widget exige assinatura Samsung local. A publicação do módulo TizenBrew e o teste na TV física estão pendentes.

### Alterado

- CI do Hub compila uma vez para os três grupos de E2E. As próximas releases incluem os dois pacotes de teste Samsung nas somas assinadas e na atestação de origem.

## [1.29.0] - 2026-12-30

### Adicionado

- Addons no Android e na TV com servidor (experimental): reprodução por conta debrid e NZB, AceStream com confirmação de P2P e bibliotecas Jellyfin, Emby, Plex e WebDAV com legendas. A preparação pode ser cancelada e a retomada pede um novo link. Ainda não foi conferido em aparelho com conta ou motor real (ADD-07, ADD-10, ADD-21).
- Addons (experimental): torrents (`infoHash`) tocam no Hub e na PWA pela sua conta Real-Debrid, AllDebrid, Premiumize ou TorBox, sem P2P no servidor. A chave se define, testa e revoga em Configurações → Addons. Nenhum dos quatro serviços foi conferido com uma conta real (ADD-07).
- Addons: selo "Em cache" nas fontes que o serviço confirma ter prontas, e pedido de link que se pode cancelar no player.
- Addons (experimental): Jellyfin, Emby, Plex e pastas WebDAV viram fileiras no Cinema do Hub e da PWA, com ficha, busca e legendas. O ponto em que você parou volta para o servidor de origem, menos no WebDAV, que não guarda posição. O login do Plex por PIN ainda não foi conferido com uma conta real (ADD-10).
- Addons (experimental): fontes AceStream tocam no Hub e na PWA pelo seu motor AceStream, definido em Configurações → Addons. Sem motor, a fonte aparece desabilitada com o motivo. Ainda não foi conferido com um motor real (ADD-21).
- Addons (experimental): fontes NZB (Usenet) tocam pela sua conta TorBox ou Premiumize. Ainda não foi conferido com uma conta real (ADD-21).
- Kodi: addon de vídeo para o Kodi 21 (`plugin.video.streamworks`), com canais ao vivo por categoria e o programa de agora, filmes, séries, busca e os favoritos do Hub, usando o token de aparelho. O zip passa a sair em cada release. A ponte por M3U e XMLTV continua igual (ADD-13).
- Continue em outro aparelho: o progresso de filmes, episódios e títulos de addon é sincronizado por título entre os navegadores e o Hub desktop do mesmo servidor, sem guardar a URL do stream (ADD-11).
- Android: filmes e episódios continuam do ponto em que você parou em outro aparelho do mesmo servidor, no celular e na TV. Tirar um título de "Continuar assistindo" vale para todas as fontes dele (ADD-11).
- Cinema: a fileira "Próximos episódios" mostra o episódio seguinte ao último que você terminou.
- Trakt e SIMKL (opcional, desligado por padrão): marca o que você assistiu e mostra a sua lista "Para assistir". O login e o envio ainda não foram conferidos com uma conta real.
- Biblioteca em JSON: Configurações → Biblioteca exporta e importa favoritos, progresso e a lista de addons, sem senha nem URL de stream.
- Linux: Flatpak experimental do Hub, com permissões mínimas, porta própria e aviso dos limites do sandbox. Sai como artefato do CI e não acompanha as releases (HUB-05).

### Corrigido

- Configuração: salvar o timeout da 1ª passagem não derruba mais o pipeline. O VOD, os avisos do Telegram e as capas das listas usam o que foi salvo na interface (CFG-00).
- Configuração: duas gravações ao mesmo tempo, pela interface, pelo bot ou por um job, não desfazem mais a alteração uma da outra. O "Desfazer" vale só para a última alteração do item (CFG-00).
- Android: ao trocar de servidor, a permissão de usar HTTP dada ao servidor anterior não volta mais ligada no novo, e o código de pareamento é apagado quando o formulário fecha ou o servidor é desligado. Os campos de busca, endereço e código passaram para a forma nova do Compose, sem mudança visual (ATV-18).
- Hub: tirar um filme de "Continuar assistindo" vale para todas as fontes dele. Antes, se ele tivesse sido visto por duas fontes, voltava pela outra (ADD-11).
- Hub: a opção Pluto TV saiu de "Sua lista ou conta" enquanto a origem entrega apenas um aviso. As listas existentes continuam salvas e o servidor tenta atualizá-las a cada 12 horas.
- Addons: o provedor Pluto TV e o `streamworks discover-fast` avisam quando a origem entrega só um clipe de aviso no lugar dos canais, em vez de criar uma lista em que nada toca. Lista que já existe mantém os canais e mostra o motivo no cartão (ADD-20).
- Validação: playlist HLS que o servidor manda em pedaços é lida inteira. Antes, só o começo contava: um aviso podia passar como canal, e um endereço cortado podia reprovar canal bom.
- Favoritos: um Hub ou um app Android com a lista atrasada não apaga mais os favoritos feitos em outro aparelho (ADD-11).
- Android TV: o banner do app no lançador mostra o nome StreamWorks. Antes havia três barras no lugar do texto (ATV-12).
- Android: na TV e no celular, a fileira "Esportes a seguir" continua no começo quando a ordem dos canais muda com o guia. Antes ela podia reabrir rolada até o fim. Fileira que a pessoa rolou, ou com o foco dentro, não se move (ATV-26).
- Cinema: quando uma conta de origem cai inteira, os filmes e episódios passam a começar por outra fonte já no reteste do mesmo dia. Se ela continuar fora no dia seguinte, saem da lista os títulos que só tinham essa fonte, e voltam sozinhos quando ela responder. Antes, a maior parte ficava até o run semanal.
- Operação: os jobs da máquina de cálculo esperam a internet depois de ligar e não rodam pelo ponto de acesso do celular; o que foi adiado roda sozinho quando a rede volta. Antes, o daily atrasado disparava sem Wi-Fi, falhava em segundos e o dia ficava sem run (OPS-08). Sem caminho até o servidor, a publicação para com uma mensagem só, em vez de tentar cada passo.
- Hub desktop: canal que passa por conversão, assistido sem som, volta perto do ao vivo depois de minimizar ou ir para a bandeja. Antes, cada saída somava o tempo fora ao atraso (COV-14).
- Hub desktop: a janela minimizada ou escondida logo depois de abrir não reaparece mais sozinha (COV-14).

### Desempenho

- Testes: a suíte Python em paralelo caiu de cerca de 2min27s para 1min51s em 4 núcleos, com os mesmos testes e a mesma cobertura do modo serial (COV-21).

### Segurança

- Configuração: credenciais de fontes, guias e da playlist remota não aparecem mais na interface, nas Estatísticas, no dashboard, no histórico nem nos relatórios. O editor mostra `***` e mantém o valor gravado (CFG-00).
- Configuração: a cópia `.bak` das listas e o histórico de alterações são legíveis só pelo dono do arquivo. Antes saíam abertos a outros usuários da máquina. Os arquivos antigos são corrigidos quando o servidor inicia (CFG-00).
- Hub: o empacotador usa as versões corrigidas de `tar` (8.2.3) e `minimatch` (11.0.25). O app instalado não leva nenhuma das duas.
- Android: ferramentas de lint e de medição do módulo de benchmark usam versões corrigidas de Bouncy Castle, Guava, Wire, Commons Lang e HttpClient. Nenhuma delas vai para o APK.

## [1.28.0] - 2026-12-28

### Adicionado

- Android: o app abre mais rápido desde a instalação, com um perfil do que é
  usado ao iniciar e navegar. Numa caixa com Android 7 a abertura caiu de 1,8 s
  para 1,0 s; num celular de 2019, de 0,48 s para 0,36 s, com menos memória.
- Android TV: instala addons por QR ou código curto, sem digitar, e mostra se a
  instalação deu certo. Precisa de um servidor com acesso por aparelho.
- Addons (experimental): portal Stalker/MAG, por endereço e MAC, em "Sua lista ou
  conta" no Hub. Traz canais ao vivo e guia, e entra desligado até ser
  habilitado em Addons.
- Android: o Cinema diz quais addons não responderam e traz os atrasados sem
  pedir de novo os que já vieram.
- Android: a página da série mostra a capa e o nome dos episódios. Sem os dados,
  usa a arte gerada e "Episódio N".
- Android: "Atualizar" mostra o andamento e o resultado.
- Android TV: a busca aceita teclado físico, e a sugestão ou a busca confirmada
  leva direto ao primeiro resultado.
- Site e documentação do Hub mostram o guia de programação e a troca
  automática de fonte quando a primeira falha.
- Hub: quando um addon demora ou falha, o Cinema e a busca dizem qual foi e
  oferecem "Tentar de novo", sem refazer o que já veio. O catálogo atrasado
  termina em segundo plano no servidor e aparece na próxima leitura.
- Addons na TV por código (servidor e Hub): a TV pede um código curto de uso
  único, e "Enviar para a TV", em Configurações → Addons, manda a URL do addon
  por ele. O servidor confere o manifesto e a rede antes, e o Hub mostra se a TV
  instalou. `STREAMWORKS_HUB_URL` (opcional) põe o endereço da PWA no QR.
- Cinema: a página da série mostra o nome dos episódios, lido da fonte ou do
  TMDB, e a capa atual da série. Sem ficha, vale a imagem que mais se repete
  entre os episódios.
- Pipeline: `IPTV_COUNTRY_SCOPE` aceita `world-news`, que mantém as emissoras
  internacionais de notícias com o país verdadeiro, sem abrir os países inteiros.
- Hub: aliases de canais, fontes de EPG e seeds da descoberta são editados em
  Configurações, com validação, motivo, importação em lote e desfazer.
- Pipeline: as listas que só têm filmes e séries ficam em `sources-vod.txt` e
  são baixadas pelo job semanal, não em todo run. Fonte fora do ar mantém a
  coleta anterior dela.
- Hub: a aba Fontes mostra o tipo medido de cada lista e deixa escolher entre
  todo run e semanal.
- Cinema: os filmes mais procurados são testados todo dia. Fonte fora do ar há
  dois dias deixa de ser oferecida, e o filme sem nenhuma fonte some da lista
  até voltar. Antes isso esperava o run semanal.
- Android e Android TV: seções do Cinema (Animes, Doramas, Novelas, Novelinhas e
  Desenhos) na aba Addons, com ou sem servidor.
- Android: no fim de um episódio aberto pelo Cinema, o player conta até o
  próximo e o abre, também na virada de temporada e no PiP. Dá para recusar.
- Android: lista de canais ao lado do vídeo, sem sair do player. Na TV, a seta
  para a esquerda a abre num canal sem busca.
- Android: tamanho da legenda (pequena, média ou grande) nos ajustes do player.
- Android: página de detalhes do canal em tela cheia, com o programa atual, o
  seguinte, as fontes e canais parecidos. A do filme mostra duração,
  classificação, as fontes por idioma e qualidade e títulos parecidos.
- Android: a busca junta canais, filmes e séries, com buscas recentes e
  sugestões por categoria.
- Hub: Configurações mostra as alterações que ainda não chegaram à máquina que
  roda os jobs e as que foram recusadas, com o motivo.
- Cinema: nas fileiras dos addons, o cartão diz quando o título está no catálogo
  e quando nenhum addon ligado tem fonte para ele, no Hub, no Android e na
  Android TV, também sem servidor.
- Pipeline: o funil de cada run mede o que o usuário encontra: logo, guia por
  horário e reserva dos canais; capa, ficha e reserva dos filmes e séries; e
  quantos títulos os addons acrescentaram.
- Hub, Android e Android TV: ao terminar, a reprodução relata quanto tempo a
  imagem andou, as travadas e as trocas automáticas de fonte, sem URL nem
  título. O funil mostra travadas por hora e o tempo travado, por cliente.
- Hub: o player troca a faixa de áudio (dublado, original) em canais HLS e DASH
  e em filmes, inclusive nos convertidos, e lembra a língua para o próximo
  título. Antes tocava sempre a primeira faixa.
- Android TV: os números do controle trocam para o canal daquela posição na
  lista, com o nome na tela antes da troca.
- Android: rádio mostra a logo e o nome da estação no player, em vez da tela
  preta, e o botão passa a ser "Ouvir".
- Android: enquanto uma fonte demora a abrir, o player diz qual está tentando e
  quantas há. A língua da legenda se escolhe também nos ajustes; com mais de
  três, o botão de legenda só liga e desliga.

### Alterado

- Android: montar o catálogo sem servidor numa caixa com Android 7 caiu de mais
  de 30 minutos para cerca de 1min15s, com os mesmos canais e grupos.
- Android: Filmes e Séries alternam entre Destaques e A–Z quando o servidor
  oferece as duas ordens.
- Android: o player mostra a fonte de um addon pela qualidade, pelo idioma e pelo
  nome, em vez de "Fonte N".
- Android: as mensagens de "Conexões" dizem o que houve e o que fazer, e na TV os
  botões têm contorno de foco.
- Android: a categoria aberta continua à vista na fileira, e o número de canais
  respeita o país escolhido.
- Cinema: Filmes, Séries e Programas abrem pelos títulos com capa, melhor nota e
  mais recentes, na mesma ordem no Hub e no Android. A ordem A–Z virou opção no
  Hub.
- Cinema: o banco de filmes e séries publicado a cada run ficou 48% menor, com o
  mesmo conteúdo.
- Guia: canal que a fonte publica sem `tvg-id` conhecido ganha a programação
  pelo nome e pelo país. Na primeira medição, 39 canais de TV a mais (Gazeta,
  Globo SP, Record Bahia).
- Android: no celular em pé, a categoria aberta é uma grade de duas colunas, e
  não mais uma fileira só com o resto da tela vazio.
- Android: a barra inferior (trilho lateral no tablet) substitui a gaveta, com
  Início, Ao vivo, Cinema, Minha lista e Buscar. Cada seção guarda a rolagem.
  Servidor, atualização, addons, estatísticas e diagnóstico ficam em
  Configurações.
- Android: o Início do celular e do tablet abre com um destaque em tela larga,
  "Continuar assistindo" com o ponto de cada filme, o que está no ar, favoritos e
  categorias, sem repetir canal entre fileiras vizinhas. "Ver tudo" abre a
  categoria em Ao vivo.
- Servidor: achar no catálogo um título vindo de addon passou de 112 ms para
  menos de 1 ms por consulta.
- Servidor: o runner do pipeline é avisado da fila por HTTP e deixa de abrir
  uma sessão SSH a cada consulta. As rotas de leitura mais usadas respondem 304
  quando nada mudou.
- Pipeline: o merge reaproveita no catálogo as entradas que se repetem de um dia
  para o outro (95% delas). Gravar as origens cai de 136 s para 50 s na medição
  com dados reais, com resultado idêntico.
- Pipeline: a poda do catálogo guarda a validação dos runs VOD antigos só na
  janela curta e apaga milhões de variantes em minutos, não em horas.
- Android: os controles do player escurecem só o alto e o pé da imagem, e o
  tempo não treme mais a cada segundo.
- Android: alvos de toque de 48 dp, títulos inteiros com fonte grande e ações
  descritas para o TalkBack. Em aparelho fraco os destaques não giram sozinhos.

### Corrigido

- Android TV: o resultado em foco na busca não fica mais cortado sob o campo.
- Android TV: quando um addon responde após "Tentar de novo", o foco vai para o
  primeiro título, e no Cinema o cartão em foco cabe inteiro na tela.
- Android TV: canal fora do ar não prende mais quem assiste. Na tela de erro, as
  teclas de canal e as setas para cima e para baixo vão ao canal vizinho.
- Android: fontes de addon com o mesmo nome ganham número na lista do player.
- Android: episódio cujo nome só repete o da série ("Série_ Título S01E03")
  aparece como "Episódio 3".
- Android: cartões, fichas e player mostram o nome da categoria ("Notícias", "TV
  Aberta"), e não o código dela ("noticias", "abertos").
- Android: o formulário de conexão com o servidor não some mais quando o catálogo
  fica pronto no meio da digitação.
- Esportes: jogos já encerrados saem da lista, e no Hub o contador da categoria é
  sempre o total da lista.
- Países e categorias: a Al Jazeera e outras emissoras internacionais deixam de
  aparecer como brasileiras, a TV Senado e outras emissoras do Brasil ganham o
  país, e "América Latina" não repete mais os canais de "Canais Oficiais".
- Pipeline: o prazo de um lote de validação HTTP vale também sem a janela
  contínua. Antes, um servidor que não respondia segurava a fila inteira.
- Pipeline: canal que só mostra uma placa de aviso ("OFFLINE", "Stream Not on
  Air" ou o encerramento da Pluto TV) e playlist terminada sem nenhum trecho não
  passam mais como canal no ar.
- Android TV: os ajustes do player abrem inteiros. Antes abriam pela metade e as
  linhas de baixo recebiam o foco fora da tela.
- Android TV: a lista de addons rola até o fim com o controle também no aparelho
  que só lê os addons. Antes parava no quinto.
- Android: título de addon para depois de três fontes que não abrem e deixa a
  escolha com quem assiste; depois de um 4K que falhou, tenta outra qualidade.
  Antes passava minutos só com o círculo girando.
- Android: o botão de pausar continua na tela, e com o foco, enquanto o vídeo
  carrega.
- Android TV: o contorno do cartão focado não encosta mais no nome, na
  programação e no ano. No Cinema, o ano fica alinhado na fileira.
- Android e servidor: sinopse e nome de addon com `&amp;` e outras entidades
  HTML aparecem como texto normal.
- Android: o filtro de país mostra o nome de todos os países, não o código.
- Pipeline: a logo que uma fonte repete em canais sem relação entre si deixa de
  ser usada. O canal recebe a logo dele ou fica com as iniciais.
- Android TV: voltar de uma categoria leva o foco à categoria de onde se saiu,
  no topo da tela. Antes a lista ficava no meio e o foco pulava para o menu.
- Android TV: "Compartilhar diagnóstico" sem nenhum app que receba o arquivo
  guarda o ZIP numa pasta que o computador lê e mostra o caminho. Antes abria
  uma janela vazia.
- Android TV: nos controles do player, o nome do canal fica embaixo. No topo ele
  caía sobre o placar da transmissão.
- Cinema: propaganda que a fonte lista como filme (telefone, link de grupo,
  aviso do dono da lista) não aparece mais entre os títulos.
- Servidor em Docker: sem `IPTV_CATALOG_AUTH_MODE` no `.env`, o gateway abria a
  leitura do catálogo a quem tivesse o endereço. Agora exige o token.
- Android TV e aparelhos com pouca memória: percorrer o Cinema não enche mais a
  memória de capas. O limite era de 77 MB na caixa de 1 GB e agora é de 29 MB.
- Hub: quem instalava o app não tinha como montar o Cinema. A tela dizia que os
  filmes apareceriam sozinhos e sugeria um comando que o pacote não instala.
  Agora Operações tem a etapa "Filmes e séries", e o Cinema vazio leva a ela.
- Hub: o servidor que só publica recusa validar e rodar etapas do pipeline. Ele
  aceitava, o resultado sumia na publicação seguinte e faltava memória.
- Hub no navegador: canais protegidos por chave voltam a tocar sem conversão no
  servidor. O proxy estragava a chave quando a origem a rotulava como playlist.
- Hub e `streamworks web`: fechar o servidor com um canal em conversão encerra a
  conversão. Antes ela seguia sozinha, ocupando o processador.
- Android: abrir um resultado da busca, ou tocar em "buscar" no teclado, recolhe
  o teclado. Antes ele cobria metade da ficha do canal.
- Android: ao transmitir um filme para o Cast, ou voltar dele para o aparelho, a
  reprodução continua do ponto em que estava. Antes recomeçava do zero.
- Hub no celular: o "voltar" (botão do Android ou gesto do Safari) fecha o
  player, a busca ou a ficha aberta. Antes trocava a página por baixo ou saía do
  app.
- Hub para Linux: atualizar o app agora traz as listas de configuração criadas
  depois da primeira instalação (aliases de logo, por exemplo), sem tocar nas
  que já existem.
- Hub para Linux: o pacote não leva mais código-fonte e bibliotecas que já estão
  embutidas. O AppImage cai de 194 para 151 MB e o app instalado, de 573 para
  348 MB.
- Hub: canal HLS em MPEG-2, MPEG-4 parte 2 ou VC-1 tocava só o som, e canal com
  áudio LATM, DTS ou AC-3 sem decoder ficava mudo, sem erro na tela. Agora é
  convertido desde a abertura, na web e no Electron.
- Hub: canal cuja origem demora mais de 12 s para responder à sondagem podia
  abrir com tela preta ou sem som. O servidor confere o que está entregando.
- Hub: a conversão de MPEG-TS ao vivo não repete mais centenas de pedidos por
  segundo ao painel que responde com um clipe curto (exige FFmpeg 5 ou mais novo).
- Servidor: publicar e implantar não esperam mais o catálogo v2, e ele deixa de
  ser montado quando nenhum aparelho o pede há 30 dias. O país pedido pelo app
  novo continua no pacote v3 em vez de vencer em sete dias.
- Android: "Testar conexão" pede o catálogo v3, já pronto no servidor, e não
  acusa mais falha enquanto o servidor monta o v2.
- Servidor em duas máquinas: o que era mudado em Configurações (fontes, filtros,
  hosts, EPGs, aliases, descoberta e ajustes) não chegava aos jobs e sumia na
  publicação seguinte. Agora a mudança vai à máquina dos jobs e volta.
- Android sem servidor: rádios, perfis novos, teto das prateleiras, filtros
  inválidos e nomes de fonte seguem as mesmas regras do servidor. Vetores
  compartilhados passam a conferir os dois lados.
- Android TV: trocar de canal a partir de "Em Destaque" percorre a categoria do
  canal, e não só a vitrine.
- Servidor: um canal com logo, vindo de fonte que o perfil não lista, tomava o
  lugar do canal de mesmo título na prateleira e em "Em Destaque".
- Addons: uma lista enviada como arquivo e cortada no meio era aceita com parte
  dos canais. Agora o envio incompleto é recusado.
- Android: a aba Addons mostrava só as oito primeiras fileiras. A lista
  adicionada por último não aparecia.
- Android: a falha de rede em Cinema e Addons aparecia em inglês e com o
  endereço do servidor.
- Android: o TalkBack lia e ativava os botões da tela escondida atrás do
  Cinema, da ficha e do player.
- Android: em "Continue assistindo", um título de addon aparecia uma vez para
  cada fonte tentada e reabria do começo.
- Android TV: em Conexões e Addons, o controle parava de responder quando o
  botão em foco sumia da tela. Os campos de Addons usam o teclado do app, porque
  o do sistema prendia as setas.

### Removido

- Operação: scripts, units e `Caddyfile` do servidor antigo na DigitalOcean,
  desativado em novembro.

## [1.27.1] - 2026-12-26

### Corrigido

- Hub, PWA e Android: canal ao vivo que cai volta sozinho em qualquer formato
  (HLS, DASH, MPEG-TS e player nativo). O player reabre a mesma fonte na hora;
  se ela não volta, passa para outra e dá a volta na lista por até 10 minutos,
  sem tela de erro. Antes, o HLS encerrado pela origem ficava parado no último
  quadro.
- Hub, PWA e Android: a volta automática respeita a pausa, o salto para trás e a
  fonte escolhida à mão. No Android ela também funciona com a tela apagada.
- Hub, PWA e Android: o atraso acumulado em travadas é recuperado aos poucos, e
  o canal reabre sempre na borda do ao vivo.
- Hub e servidor: o FFmpeg pedia sem pausa a lista HLS que chega sem
  `Content-Length` (milhares de pedidos por segundo à origem, com risco de
  bloqueio) e o canal não abria por esse caminho.
- mpv: canal ao vivo encerrado pela origem reabre em vez de fechar.

## [1.27.0] - 2026-12-25

### Adicionado

- Fontes: Pluto TV Brasil e Whale TV+ (Llorchico), três listas Ramys 2027 e as
  séries dorama do DEVianaFlix.
- Pipeline: `IPTV_COUNTRY_SCOPE=br,us-sports` publica os canais do Brasil e só
  os esportes dos Estados Unidos, sem abrir o país inteiro.
- Pipeline: o VOD testa duas mídias de cada grupo (conta e tipo). Se as duas
  abrem, aceita o resto do grupo; se não, amplia o teste.
- Pipeline: inventário privado das listas favoritas do GitHub, por revisão. Ele
  não ativa fonte nenhuma sozinho.
- Pipeline: dicionário revisado de correspondências entre o VOD e o TMDB
  (`src/vod_title_aliases.json`, 925 títulos). Ele vale antes de qualquer busca
  e não expira com o cache de fichas.
- Pipeline: o casamento com o TMDB usa também a capa que a fonte traz, o id do
  IMDb no `tvg-id`, o título original colado ao brasileiro e o título cortado
  num separador. A capa nunca decide sozinha.
- Pipeline: a sequência numerada que o TMDB chama pelo subtítulo ("Shrek 4")
  ganha ficha pela coleção do filme.
- Telegram: o resumo do enrich mostra quantos títulos do catálogo inteiro têm
  ficha, quantos estão sem e quantos ficam fora da busca. Antes, os números da
  execução pareciam o total.
- Pipeline: a fonte grande que esvazia gera aviso no Telegram no mesmo dia, com
  o prazo do cache que ainda a cobre. Antes ela só sumia quando o cache vencia.
- Cinema: cada filme e cada série aparece uma vez, com todas as fontes dentro.
  No catálogo de 24/12, 171.118 linhas viraram 28.841 filmes. A API ganha
  `view=titles` e `/api/vod/sources`; os apps já instalados seguem com o
  formato antigo.
- Hub, PWA e Android: quando a fonte de um filme falha, o player passa para a
  próxima no ponto em que ele estava. A ficha do Hub deixa escolher a fonte, e
  o título salvo abre com as fontes atuais do catálogo.

### Alterado

- Cinema: os 234 nomes de gênero das fontes viram 25 gêneros em português. A
  ficha do TMDB manda, e o nome da estante só completa.
- Control Room: o resumo do Cinema vem pronto no banco, e a geração nova é
  conferida fora do pedido.
- Control Room: o índice de canais ocupa cerca de metade da memória e responde
  às consultas por bits, sem varrer os canais. A lista antiga só é carregada
  quando uma tela a usa e sai depois de 10 minutos parada, e o catálogo do
  Android é montado num processo à parte. Na troca de run, o índice anterior
  responde até o novo ficar pronto.
- Pipeline: o canal que está no ar só sai da lista com prova. Quem reprova ganha
  um segundo teste no mesmo run, falta de sinal de país não tira mais o canal,
  e o que sumiu da fonte continua no pool por `IPTV_LINEAR_CARRY_DAYS`.
- Pipeline: a trava do daily não conta como perda o canal que morreu com prova,
  até o teto de `IPTV_PUBLISH_MAX_DEAD_PCT`.
- Pipeline: com `IPTV_TVG_TYPE_VOD=1`, a trava do daily não conta como perda
  o filme que passou ao VOD publicado, provado por endereço e título.
- Pipeline: o VOD semanal mantém por até 28 dias os títulos de uma origem que
  sumiu das listas, desde que ela passe de novo no teste
  (`IPTV_VOD_CARRY_DAYS`). O resumo do Telegram mostra quantos foram mantidos.
- Cinema: karaokê, clipes, cinejornais, conteúdo adulto e minisséries verticais
  não recebem mais ficha do TMDB e mantêm a capa da fonte. A ficha era a de um
  filme homônimo.
- Cinema: partidas e outros eventos esportivos e comerciais de TV saem de
  filmes e séries e vão para os programas gravados. Curta ou especial que a
  fonte cadastra como série de um episódio vira filme, no gênero
  "Curtas e especiais".

### Corrigido

- Hub e Android: a mesma rede em países ou estados diferentes ("ESPN" do Brasil
  e a da Argentina) vira cards separados, e a troca de qualidade não abre mais
  a edição de outro lugar.
- Pipeline: o full para quando a rede da máquina cai, em vez de reprovar canais
  vivos, e a coleta de listas grandes retoma o download interrompido.
- Pipeline: o canal que está no ar não sai mais da lista porque outra fonte dá
  outro país ao mesmo endereço, porque o país estava só no grupo da fonte ou
  porque o host foi bloqueado automaticamente antes do teste.
- Pipeline: o filme que ainda está na lista de canais espera ali até o VOD
  publicado o servir, e o job de VOD passa a buscá-lo também nessa lista.
- Pipeline: a trava reconhece o filme que passou ao VOD mesmo quando a
  pontuação do título mudou.
- Android TV: o recorte por país não perde mais canais quando o run publica
  muitos canais estrangeiros. O orçamento do catálogo cortava antes do recorte;
  no run de 24/12, 502 dos 2.204 canais do Brasil não chegavam à TV.
- Hub e Android: playlist HLS servida como `.txt` ou `text/plain` toca.
- Hub e Android: filme salvo num aparelho é reconhecido como filme nos outros,
  e não como canal ao vivo com a URL do dia em que foi salvo.
- Hub e Android: um vídeo curto no lugar do filme (aviso de "fora do ar") não
  apaga mais o ponto em que ele estava.
- Cinema: a segunda parte de uma obra ("[Parte 2]") não recebe mais a ficha da
  primeira.
- Hub: a capa não vira mais monograma ao trocar de fonte, e o mesmo filme não
  se repete em "Assistidos recentemente".
- Pipeline: o daily retido pela trava não consome mais a carência de falhas dos
  canais que continuam publicados.
- Pipeline: episódio escrito como "T01E152" entra na série certa, em vez de
  virar uma série com um episódio só. Filmes chamados "4x4" ou "10x10" deixam
  de ser episódios, e a série "4x4 Sob Medida" recupera o nome.
- Pipeline: daily retido pela trava dos canais entrega mesmo assim o inventário
  de VOD do dia. O job semanal lia a lista da véspera.
- Cinema: o filme que a fonte entrega cortado na vírgula ("Cravo e Canela")
  volta a ter o título inteiro ("Gabriela, Cravo e Canela").
- Cinema: fichas de homônimos trocadas ("Dumbo" de 1941 com a do filme de 2019)
  e de sequências com a ficha do primeiro filme são refeitas.
- Cinema: `&#039;`, `&amp;`, texto com a codificação trocada e ano repetido saem
  dos títulos.
- Pipeline: título marcado sem correspondência é consultado de novo quando as
  regras de casamento mudam, sem esperar os 7 dias.

## [1.26.1] - 2026-12-21

- Corrigidas as dependências do pacote nativo do Arch. O ensaio da release
  instala o pacote com resolução de dependências.
- Instalador com verificação do manifesto assinado, assinaturas GPG individuais
  para os binários e validação do AAB com carimbo de tempo e bundletool.
- Os testes do Cinema aguardam o foco da janela antes da primeira tecla na TV.

## [1.26.0] - 2026-12-20

### Adicionado

- Administração mostra a versão instalada do Hub.
- Hub e PWA ganham atalhos personalizáveis, Minha lista e páginas para
  retomar títulos, consultar o histórico e explorar o guia, esportes e rádio.
- Em Playlists, os interruptores mostram quais listas alimentam o Ao vivo
  neste navegador. É possível combinar as listas publicadas por seção.
- A busca identifica o addon de cada resultado e inclui Animes, Doramas,
  Novelas, Novelinhas e Desenhos.
- Cinema: seções de Animes, Doramas, Novelas, Novelinhas e Desenhos. Uma
  barra de cartões no topo mostra cada seção com capas e contagem, e a
  escolhida filtra as fileiras dos addons e o catálogo próprio. O título entra
  na seção pelo tipo ou pelo nome do catálogo do addon, pelo grupo da lista
  (`Series | Dorama`, `Animes Dublados`) ou pelo gênero do catálogo próprio
  (`Dramas Curtos` é novelinha). Addons de anime, como o Anime Kitsu, passam a
  mostrar as fileiras, que antes eram descartadas. Com muitos addons, o
  Cinema abre doze fileiras e guarda o resto atrás de "Mostrar mais fileiras".
- Pipeline: trava de queda no daily. Se os publicados caem mais de 30%
  (`IPTV_PUBLISH_MAX_DROP_PCT`) em relação ao snapshot no ar, o snapshot novo
  é gravado, mas o ponteiro não muda: o host segue no run anterior. O Telegram
  recebe as contagens e as fontes que mais perderam entradas, e
  `streamworks cli publish-held --run-id RUN_ID` publica o run quando a queda
  for esperada. O limite vem de 30 pares de dailies, em que a pior queda normal
  foi de 5,4%.
- Control Room: uma linha no log por montagem do catálogo v2, com o run, o
  escopo, o tempo e quem a disparou (a ronda ou o pedido de um aparelho).
- Control Room: `POST /api/playback-events` recebe dos clientes se cada
  reprodução abriu ou não, com o tempo até o primeiro quadro e a classe do
  erro, sem URL nem título. O funil de cada run ganha a seção `playback`, com
  a taxa de sucesso e a abertura p50 e p90 de canais e de filmes e séries.
- Hub e PWA: cada reprodução relata ao backend se abriu, com o tempo até o
  primeiro quadro ou a classe do erro. A troca automática de fonte conta como
  a mesma tentativa.
- App Android (celular e TV): cada reprodução relata ao servidor se abriu,
  com o tempo até o primeiro quadro ou a classe do erro do player. Sem
  servidor configurado, nada é guardado.

### Alterado

- No celular, a barra inferior ocupa menos espaço e as fileiras do Cinema
  dão prioridade às capas. O Hub carrega os painéis administrativos e os
  motores HLS e DASH sob demanda.
- Site: a página inicial ficou cerca de um quarto mais curta. Premissas,
  princípios, tecnologias e qualidade viraram uma seção só, as plataformas
  entraram em "Por que usar" e as ilustrações genéricas deram lugar às
  capturas reais. No celular, a vitrine e as novidades deslizam para o lado,
  o APK aparece primeiro nos downloads, e um toque abre a captura em tela
  cheia. O changelog recolhe as versões antigas, tabelas e blocos de código
  mostram uma sombra quando há mais conteúdo para o lado, o cinza mais fraco
  passou a ter contraste de 5,8:1 e nenhum link ou texto fica abaixo de 24 px
  de altura ou de 12 px de fonte.

### Corrigido

- A busca em Ao vivo separa canais e rádios dos filmes e episódios. A aba
  Rádio também funciona quando só a playlist geral foi publicada.
- O player mantém a posição do filme ao avançar ou retomar uma conversão
  com FFmpeg. O Android trata redirecionamentos de transmissões ao vivo.
- Site: a barra do topo ficava transparente no Chrome e no Firefox (o
  minificador descartava o `backdrop-filter`) e o texto da página aparecia
  por trás dos links. Cinco páginas da documentação rolavam para o lado no
  celular por URL e código longos, e a página de cobertura mostrava nove
  badges quebrados, bloqueados pela política de segurança. A imagem do Hub
  desktop não promete mais Windows e macOS, a home cita mais de 4.000
  testes e as novidades mostram só frases inteiras de mudanças para quem usa.
  O guia do Kodi perdeu os caminhos de uma máquina específica.
- Cinema: série cujo título vem com o nome em português colado ao original
  ("Vidas Partidas Paramparca") ganha ficha. A busca tenta pedaços do título
  e só aceita um resultado quando as duas partes batem com o nome, o nome
  original ou um título alternativo do TMDB. Em 30 séries sem ficha, achou 10
  (4.632 episódios).
- Pipeline: uma fonte que passa a responder só o cabeçalho `#EXTM3U`, sem
  nenhuma entrada, conta como falha no fetch. O espelho e o último raw bom
  dos 7 dias anteriores entram no lugar, como em qualquer fonte fora do ar.
  Antes o daily publicava sem ela (85% menos streams em 2026-12-15).
- Implantação do host: quando o `Caddyfile` muda, o gateway é recriado. Ele
  lê o arquivo por bind mount e roda sem a API de administração, então uma
  rota nova ficava fora do ar até alguém recriar o contêiner à mão.
- Pipeline: uma definição só do resultado da validação (`validation_outcome`).
  O índice de canais e o funil do país dão à falha a mesma classe do validate
  (`dead_http`, `transient`, `not_tested`...), e o total de transitórios é um
  número só no funil e no gate da full; antes o mesmo run tinha três. A
  histerese passa a segurar também as falhas `http_5xx`, `rate-limited` e
  `transient`, que o validate já tratava como transitórias.
- Pipeline: a janela de 7 dias do cache de fonte conta a partir do download
  real. A cópia recuperada grava ao lado (`<fonte>.m3u.origin`) o dia de onde
  veio, e recuperar de uma cópia mantém esse dia. Antes cada cópia virava o
  "download de ontem" do daily seguinte, e uma fonte que continuava vazia
  ficava no catálogo para sempre.
- Addons: o MediaFusion instala. O id dele tem uma barra vertical
  (`stremio.addons.mediafusion|elfhosted`), e o app só aceitava letras,
  números, ponto, hífen e sublinhado no id de um addon. Agora valem também
  `|`, `:`, `@`, `+` e `~`, no servidor e no app Android.
- Addons: o motor de torrent toca o filme certo. Num torrent com uma imagem
  listada antes do vídeo (o padrão do YTS), o player recebia a imagem: o motor
  numera os arquivos pela ordem do nome, e o app somava 1 ao índice do addon,
  que conta pela ordem do torrent. Agora o nome do arquivo que o addon manda
  decide, o índice só vale quando aponta um vídeo, e no resto toca o maior
  arquivo de vídeo.

## [1.25.1] - 2026-12-15

### Corrigido

- Página "Ao vivo" do Hub: o cartão de um programa que acabou passa para o
  programa seguinte, e a lista é buscada de novo, em vez de mostrar o que já
  terminou até a atualização de 5 minutos.
- Busca do Hub: o título de filme e de série quebra em duas linhas. Cortados
  numa só, títulos que diferem só no fim pareciam o mesmo.
- Cinema no app Android: quando o servidor está reiniciando (HTTP 502, 503 ou
  504), a mensagem diz que é passageiro e pede para tentar de novo.
- Hub no toque: a página não dá mais zoom por toque duplo.
- Cinema no app Android: o mesmo filme não aparece mais em dois cards quando
  uma fonte traz o ano no título e a outra não; a capa que não carrega
  mostra a inicial do título em vez de uma caixa vazia; e, na TV, o pôster em
  foco continua na tela quando se segura a seta do controle.
- Busca do Hub no iPhone: com o teclado aberto, a página de baixo aparecia
  entre o painel da busca e o teclado. O painel agora cobre a tela e só a
  lista de resultados recua.

## [1.25.0] - 2026-12-14

### Adicionado

- App Android: "Dispositivo e servidor" diz se o servidor oferece o índice de
  canais (com o número de categorias), se o app está usando o catálogo do
  aparelho, se o token foi recusado ou se o servidor não respondeu, e tem o
  botão "Verificar o índice de canais". O catálogo do aparelho continua disponível sem índice.
- Página "Ao vivo" com a programação do guia (EPG): os esportes no ar
  agora, com horário e progresso, os próximos programas de esporte em ordem
  de horário e o que passa em cada categoria. A aba Ao vivo abre nela; as
  grades de canais ficam nos atalhos do topo e em "Ver canais". Rota nova
  `/api/guide/now`.
- Bancada do app Android para o antes e depois de cada tarefa:
  `tools/android_device.sh lock` dá um dono por aparelho (quem não segura a
  trava recebe exit 4 com o dono e a idade dela, e a trava fica com quem
  trabalha mesmo que o `lock` morra), `tools/android_bench.sh` mede abertura
  a frio, memória, fluidez, disco e carga do catálogo só com teclas e grava
  um JSON sem serial nem host, com o hash do APK medido, e
  `tools/android_bench_report.py` gera um diretório que vale sozinho, com a
  tabela, o gráfico SVG e a página com as capturas lado a lado, apontando o
  que piorou além da margem de ruído e o que deixou de ser medido.
- Catálogo por país no modo conectado do app Android. O servidor aceita
  `GET /api/catalog-v2/manifest?country=BR` e entrega só os canais que têm
  edição do país (com as fontes do país e as sem país), com categorias,
  contagens e emissoras refeitas; sem o parâmetro a resposta é a mesma de
  antes. País bem formado sem nenhum canal responde 404
  (`country_not_available`) e código malformado, 400. No app, "Conexões"
  ganhou a opção "Catálogo" (Brasil ou Todos os países), com cada opção
  focável pelo controle da TV (ainda não conferido na caixa). Quem nunca
  escolheu fica com Brasil na TV de pouca memória e com todos os países no
  celular. A busca oferece "Buscar em todos os países", logo abaixo da
  contagem de resultados, quando o catálogo na tela é o do Brasil. Com
  servidor antigo, ou sem canais do país, o app usa o catálogo completo e a
  opção mostra qual catálogo está em uso e por quê.

### Alterado

- App Android, com servidor que tem o índice de canais: a tela de categoria
  carrega os canais do servidor em páginas, com os mesmos canais do Hub
  (funcionando, classificação livre e o país do recorte em uso), em uma grade
  só, na ordem do servidor. O controle remoto e o toque permitem filtrar
  país, qualidade, formato, saúde, classificação, emissora e modalidade.
  A ficha mostra a saúde das fontes e a bandeira onde o sistema a suporta.
  O player usa os canais já carregados na categoria para trocar de canal.
  "Todos os Canais" e "Em Destaque" continuam como antes.
- `/api/channel-groups/lookup` aceita `country` (o filtro de país da grade):
  o canal com edição do país vem com ela na frente. Sem o parâmetro a resposta
  não muda. O app manda o país do recorte em uso.
- App Android, com servidor que tem o índice de canais: "Favoritos" e
  "Continue assistindo" mostram o canal como está hoje no servidor (nome, logo
  e fontes funcionando) em vez da cópia guardada, e "Favoritos" passa a ter um
  card por canal quando várias fontes do mesmo canal estão favoritadas; o
  coração cheio desse card tira todos os favoritos do canal de uma vez. Sem
  índice, sem resposta ou para canal que saiu do catálogo, nada muda.
- Dependências e ferramentas na versão mais nova publicada. Python: o topo
  da matriz e a imagem Docker passam a 3.15 (`python:3.15.3-slim-trixie`); o
  piso continua 3.11 e o runtime embarcado sobe para CPython 3.11.18
  (python-build-standalone 20261211). O fuzz fica na 3.14 até o atheris
  publicar wheel cp315. ruff 0.17.7, idna 3.22 e o fechamento do pip-audit
  regenerado. Hub: TypeScript 7.0 compila (`tsc` nativo, alias
  `@typescript/native`) e o typescript-eslint segue na API do 6.0 por
  `@typescript/typescript6`; Electron 45.7, Vite 8.4.3, ESLint 10.17, jsdom
  31.3 e Bun 1.4.5. Site: Astro 7.5.1. Android: Kotlin 2.5.0, Gradle 9.9.4,
  Compose BOM 2026.12.00, Lifecycle 2.11.1, Coil 3.7.0 e `compileSdk` 37.2.
  CI: codeql-action 4.39.7, gradle/actions 6.5.0 e unbound 1.26.3.
- Gateway: as rotas do índice de canais (`/api/categories`,
  `/api/channel-groups` e `/api/category-brands`) passam a sair por
  `/catalog/api/`, só em GET e com o token do aparelho, como Cinema e
  Estatísticas. Na LAN o Hub continua lendo sem token. É o que o app Android
  precisa para usar os mesmos filtros do Hub.
- `/api/channel-groups/lookup` (cards por chave ou por id de fonte, a rota dos
  favoritos) responde pelo índice de canais quando ele está ativo, no mesmo
  formato de `/api/channel-groups`, com `source` e ETag, e passa a sair pelo
  gateway em `/catalog/api/channel-groups/lookup`, só em GET e com o token do
  aparelho. Sem índice a resposta é a de antes. Até 500 chaves por pedido.
- Início do Hub: só os canais da pessoa. Favoritos numa grade e os assistidos
  recentemente numa fileira, com botão de limpar. Saíram o status do backend,
  a faixa de plataformas e "Continuar assistindo", que fica no Cinema.
- "Continuar assistindo" no Cinema: cartão deitado com a capa, quanto falta,
  a barra de progresso e um botão para tirar o título da lista.
- Busca única: um campo com três escopos (Ao vivo, Filmes, Séries). No Ao
  vivo o resultado é o card do canal, com as fontes agrupadas; "Carregar
  mais" traz a página seguinte; a série abre a ficha no Cinema. Com o teclado
  virtual aberto, a lista termina onde ele começa.
- Player: os canais vizinhos da lista de origem aparecem no painel do canal,
  para trocar sem sair dele.
- Navegador e PWA: o menu mostra Estatísticas no lugar de Operações. O
  pipeline não roda ali; Operações segue no app desktop.
- A interface não usa mais emoji. País aparece como sigla (BR, AR) e os
  símbolos de status viraram ícones.

- Hub no celular e no tablet: com o aparelho em pé, o player mostra o vídeo
  no topo e, abaixo, a programação, as fontes e a conexão. Pausar fica no
  centro; em filme, dois toques num lado pulam 10 s; no ao vivo, deslizar na
  vertical troca de canal.
- Busca no toque: o "buscar" do teclado recolhe o teclado em vez de tocar o
  primeiro resultado, o campo não capitaliza nem corrige o texto e ganhou
  botão de limpar.
- No celular, o menu deixa de repetir a marca, a busca e os destinos da barra
  de abas; deitado, a barra de título some.
- Mini-player no celular: barra compacta acima das abas, com miniatura,
  título, pausar e fechar, no lugar do cartão de vídeo que cobria um terço
  da tela. As folhas de filtro e de fontes passam por cima dela.
- Alvos de toque de 44 pt nas opções de filtro, no seletor de fontes e no
  chip de fontes do card no iPad.
- Janela do ao vivo normalizado de 18 s para 30 s
  (`IPTV_TRANSCODE_HLS_KEEP` passa de 6 para 10).

### Corrigido

- Cinema: a busca mostra no cabeçalho o número de títulos que estão na
  tela, o episódio não repete o nome da série quando a fonte o escreve duas
  vezes, e o botão "Cinema" do painel de conexões abre a tela do app em vez
  do Hub no navegador.
- Cinema na TV, pelo controle remoto: ao sair de uma série o foco volta ao
  pôster dela, com a aba, a busca e a posição da grade preservadas, e ao
  fechar a ficha de um episódio volta ao episódio. A ficha de um título
  indisponível abre com o foco em "Voltar" em vez de ficar sem foco. A
  rolagem não repete nem pula títulos quando o servidor manda repetidos, a
  temporada aberta é a que o servidor indica e o nome do episódio não perde
  palavras que contêm o nome da série.
- Barra de busca do player do Hub: `setPointerCapture` e
  `releasePointerCapture` lançam `NotFoundError` quando o ponteiro já não
  está ativo (`pointercancel`, eventos sintéticos, jsdom 31.3), e o erro
  interrompia o seek e a retomada do vídeo. A captura agora é opcional.
- Sincronização do app Android logo depois de uma publicação: o primeiro
  pedido do manifesto esperava o servidor carregar a playlist nova, montar
  o catálogo v2 e o recorte do país, e o app desistia aos 12 s. O servidor
  agora começa a remontar sozinho, em até 30 s depois do run novo, o catálogo v2 e os
  recortes dos países que os aparelhos já pediram.
- Implantação do host: duas implantações ao mesmo tempo (a manual e a do
  timer) trocavam o renderer juntas e o PWA ficava sem arquivos (404).
  Agora há uma trava na máquina de cálculo e outra no host.
- App Android, "Continue assistindo": três edições do mesmo canal apareciam
  como três cards, com o título cru da fonte. Agora é um card por canal, com
  o nome e o logo do card; ele abre a ficha, e "Assistir agora" toca primeiro
  a fonte assistida por último. Canal fora do catálogo em uso, edição de
  outro país com o catálogo só do Brasil e filmes, episódios e títulos de
  addon continuam na fileira como antes.
- App Android, ficha do canal: o card dizia "4 fontes" e a ficha mostrava uma
  qualidade só. A ficha lista as fontes do card (país da edição em sigla,
  qualidade e "Fonte N"), cada uma tocável pelo toque e pelo controle, com a
  denunciada marcada. O número de fontes do card, do destaque, da linha da
  busca, da ficha e do player passa a sair da mesma conta (uma fonte por URL
  tocável), e o player não tenta mais fonte de URL vazia ou repetida. Na TV,
  os ajustes do player listam as mesmas fontes.
- App Android na TV: o cabeçalho deixa de mostrar a contagem de canais e
  fontes e a idade do catálogo, que passam para "Conexões" (também no
  celular, onde o cabeçalho não mudou); o card sem logo troca a placa magenta
  por uma placa neutra com iniciais discretas (a placa ainda não foi vista
  na caixa).
- Coração do card: o toque abria o player em vez de favoritar, porque a
  camada do ícone de play cobria o botão.
- Favoritar pelo "Assistidos recentemente" ou pela busca: o coração voltava a
  aparecer vazio e um segundo toque criava outro favorito do mesmo canal.
- Fileiras de canais: a borda de cima e a da esquerda do card em foco saíam
  cortadas pela área de rolagem.
- Logo com host fora do DNS: o proxy respondia 403 "host bloqueado" e repetia
  a consulta a cada card. Agora responde 502 e lembra do host por dez
  minutos; o Hub não pede de novo, na mesma sessão, o logo que falhou.
- Menu fechado no celular seguia alcançável pelo leitor de tela e pelo Tab.
- Player no toque: com os controles escondidos, um toque no canto do vídeo
  fechava ou minimizava o player, porque os botões invisíveis seguiam ativos.
- Busca em tela de 375 pt: a lupa sumia e o botão de fechar saía cortado.
- Filtros no celular (País, Modalidade, Emissora e os demais): a folha de
  opções abria invisível, recortada pela máscara de esmaecer da faixa.
- Filtro País em "Em Destaque" abria vazio: a rota da vitrine não devolvia os
  países dos canais.
- Hub no iPhone e no iPad: canal HEVC em HLS tocava só o áudio, com a tela
  preta. O player da Apple só mostra HEVC em fMP4 `hvc1`; o Hub agora lê o
  manifesto antes de tocar e o servidor copia o HEVC para esse formato, sem
  recodificar. Filmes HEVC seguem o mesmo caminho. Para playlists que não
  declaram o codec, o Hub lê o codec no começo do primeiro segmento; MPEG-2 em
  MPEG-TS segue a mesma regra. Como última defesa, o player confere os quadros
  decodificados e troca de caminho quando só o áudio avança.
- `/stream-seg` recusa índice que não seja número ou `init`.
- Operação: a exportação do `main` mantém o diretório `apps/hub/out/renderer`
  que o compose monta. Sem ele o Docker o criava como root, a exportação
  seguinte falhava e a implantação do host parava.
- Android, cache do catálogo: os pedaços de catálogos antigos nunca saíam do
  aparelho (113 MB para um catálogo de ~40 MB na caixa de 1 GB). Agora fica
  só o catálogo atual; o anterior sai quando o novo termina de baixar.
- Android, cache local corrompido: o app pedia o catálogo inteiro no formato
  antigo, de uma vez em memória, o que numa caixa de 1 GB pode derrubá-lo.
  Agora ele refaz o catálogo pelos pedaços que já estão no aparelho. O
  formato antigo só é pedido a servidor que não tem o novo, e é lido aos
  poucos, sem guardar a resposta inteira em memória. Se o servidor falha no
  meio, o app mantém o catálogo que já tinha e avisa; na primeira instalação,
  sem catálogo nenhum, ele monta o catálogo pelas fontes embarcadas, como
  antes.

## [1.24.0] - 2026-12-12

### Adicionado

- Motor de torrent no servidor (ADD-08), desligado por padrão. Com o serviço
  `torrent` do compose no ar e `STREAMWORKS_TORRENT_URL` definida, um stream
  `infoHash` de addon toca pelo Control Room, com busca no filme (`Range`). O
  aparelho não entra no enxame; o IP do servidor entra, e o Hub avisa em cada
  stream. O cache é em memória, com tetos de memória, banda e conexões.
- Pluto TV direto da origem (ADD-20). Em Configurações → Addons, "Sua lista
  ou conta" ganhou a opção "Pluto TV": canais, categorias, logos e guia vêm
  da API pública da origem, na região do servidor, sem lista de terceiros.

- Android: streams DASH com ClearKey (ADD-18) e, no modo sem servidor, os
  formatos de lista novos (gzip, XSPF, PLS, JSON), os canais e as rádios do
  Saimo com as fontes alternativas e a sinopse do filme da conta Xtream
  (ADD-22). O seletor de fontes mostra o rótulo de cada fonte. Entrada com
  DRM Widevine ou PlayReady aparece com o motivo e fica fora da escolha
  automática.

- Capa e sinopse por TMDB para filmes e séries de lista sem arte (ADD-17):
  o cache de fichas do pipeline é lido para os títulos das listas do
  usuário, e o que falta é consultado em segundo plano, com orçamento
  diário. No acervo do Saimo, 76% dos títulos de uma amostra já tinham
  ficha.

- Streams DASH com ClearKey nas listas e no Hub (ADD-18): a `chave:` do
  Saimo e o `license_key` do Kodi em listas M3U chegam ao player, que
  entrega as chaves ao dash.js. As 15 fontes do Saimo que ficavam de fora
  passam a entrar.

- Lista do Saimo pelo celular e pela TV (ADD-22): o endereço colado em
  "Lista M3U" é lido como Saimo pelo servidor, o card mostra "Lista do
  Saimo" e as capas `http` das listas aparecem no aparelho.

- Conta Xtream com dados da API do painel (ADD-16): canais sem `tvg-id`
  ganham o id de guia do painel, séries ganham sinopse, elenco, ano, nota e
  capa, e filmes ganham ano, nota e a sinopse ao abrir a ficha. Numa conta
  real, 954 de 2.281 canais passaram a ter guia.

- Listas do usuário em mais formatos (ADD-19): M3U compactado (`.m3u.gz`),
  XSPF, PLS e JSON de canais, por URL ou por arquivo, reconhecidos pelo
  começo do arquivo. Gzip que abre acima do limite e XSPF com `DOCTYPE` são
  recusados.

- Lista do Saimo como provedor embutido (ADD-15). Em Configurações → Addons,
  "Sua lista ou conta" ganhou a opção "Saimo": o endereço de canais ou o de
  filmes entra como lista, com as fontes alternativas de cada canal, filme e
  episódio no seletor de streams (qualidade, dublado ou legendado). O
  conversor (`src/addon_saimo.py`) lê o formato próprio do Saimo; um
  `canais.txt` colado como lista ou enviado como arquivo também é
  reconhecido.

- Registro completo das mensagens do Telegram em
  `logs/telegram-messages.jsonl`, com rotação por tamanho
  (`STREAMWORKS_TELEGRAM_MESSAGES_MAX_BYTES`) e permissão 0600; o
  `telegram-sent.log` guardava só 240 caracteres (AUD-48).

- Cobertura do relatório estático (COV-11): o `app.js` é medido no Chromium
  pela cobertura V8 do `dashboard.spec.ts` (`tools/coverage/coverage_dashboard.sh`
  e `v8_to_lcov.py`), com job no workflow `Coverage`, piso e badge; deixa de
  aparecer como 0% estimado.
- Política de custo por fonte em modo sombra (PIPE-06): `streamworks cli
  source-policy` (e o source-health de sexta) propõe ordem, frequência e
  quarentena por custo por válido sem tirar canal que só uma fonte entrega, e
  grava o antes e o depois por fonte e por host em `source_policy.json`. Nada
  é aplicado.

- Fuzzing de EPG, relay HLS e configuração (COV-15): `tools/fuzz/fuzz_epg.py`,
  `fuzz_hls.py` e `fuzz_config.py` rodam no workflow `Fuzzing`, um job por
  alvo, com sementes sintéticas e testes de regressão no `pytest`.

- Lock global dos jobs pesados e cadência por tipo (PIPE-04): daily,
  full-validation e VOD nunca rodam juntos (o VOD tinha só o lock dele). Quem
  espera o lock avisa no Telegram e aparece como "aguardando lock" no
  histórico de runs do Hub; quem desiste registra o motivo. A cadência do
  daily (24h a 6h), da full e do VOD vira ajuste do catálogo e chega aos
  timers do systemd em até 5 minutos.
- Cobertura do site público (COV-18): `tools/coverage/coverage_site.sh` mede
  `site/src/` e `site/scripts/` com o Vitest v8, o workflow `Coverage` publica
  o componente `site` com piso e badge, e o conferidor do build
  (`check-dist.ts`) ganhou testes.

- Filtro de emissoras só com emissoras de verdade (CAT-05): a lista
  "Emissoras" deixa de trazer campeonatos, eventos e pacotes (Campeonato
  Paranaense, NBA League Pass, NHRA Championship); entram família do
  registro, marca com mais de uma edição, logo próprio ou presente na base de
  referência.
- Latência por rota no Control Room (OPS-05): p50 e p95 das rotas `/api/` no
  card "Latência das rotas" da aba Operações, com alerta quando o p95 do proxy
  de logo ou de `/api/channel-groups` passa do limite
  (`STREAMWORKS_LATENCY_LIMITS`).
- Nome legível da fonte (HUB-09): o seletor de fontes do Hub, o player, a
  busca, o destaque e o Android mostram "Alice TV" em vez de
  `rsrch40-alice-tv-m3u`; a fonte que toca mostra a resolução real do vídeo.

- Auditoria de classificação em todo run publicado (CAT-03): o
  `post_publish.sh` roda `tools/audit_channel_classification.py --index` sobre
  o índice único e grava `data/reports/classification-audit.json`; a aba
  Operações mostra o card "Classificação" com o total de achados e as
  palavras-chave que puxam canais de outra categoria.

- Implantação contínua do host de publicação (OPS-01): a cada publicação,
  `tools/ci/deploy_host.sh` leva o `origin/main` ao host quando a revisão do
  control-room de lá ficou para trás. O renderer do Hub é montado na máquina
  de cálculo; no host, o control-room só é trocado depois do healthcheck, e
  falha volta imagem, renderer e checkout à versão anterior.

- Aviso de derivados do snapshot (OPS-02): `post_publish.sh` grava cada passo
  (playlist do Brasil, índice de canais e a nova conferência
  `channel_index_build.py --verify`) no run-state e avisa no Telegram, no
  mesmo run, quando algum falha ou quando o índice gravado é de outro run.
- Versões visíveis (OPS-03): `/api/state` e `/api/operations/overview` trazem
  o bloco `versions` com a revisão do código do host, checkout e imagem da
  máquina de cálculo, `run_id` do índice e do snapshot publicado e o
  resultado dos derivados. A aba Operações do Hub mostra o card "Versões" e
  explica cada divergência. A imagem grava `STREAMWORKS_REVISION` também no
  ambiente.
- Índice único de canais (`streamworks channel-index`): todas as URLs do run,
  não só as validadas, com categoria, país, qualidade, formato, saúde e
  classificação (+18). O Hub filtra por todos eles; as abas viram filtros
  pré-aplicados, a tela abre nas funcionais com "Saúde: Todas" para ver o
  resto, e `/api/catalog.m3u` exporta qualquer filtro como playlist.
- Playlist por país: `streamworks playlist-pais --pais XX` (atalho
  `playlist-brasil`) grava a playlist completa do país, por seção (Abertos,
  Esportes, Eventos ao Vivo, Notícias, Filmes e Séries, 24 Horas, Infantil,
  Documentários, Variedades, Música, Religiosos, Rádios e Internacional), e o
  funil do país em `data/reports/`. Os jobs `daily` e `full` geram e publicam
  a do Brasil.
- Catálogo de referência de canais (base do iptv-org): país, prateleira, logo
  oficial e conteúdo adulto para cada entrada, no Hub e na playlist por país.
  Telecine, HBO Family, Multishow, Gloob e Megapix sem país passam a contar
  como brasileiros.
- Liberação parcial do cofre: a cada run, 5% dos streams em descanso (25% dos
  canais de família) voltam à validação (`IPTV_STREAM_VAULT_PROBATION_PCT`,
  `IPTV_STREAM_VAULT_PROBATION_KNOWN_PCT`).
- Registro de famílias de canais (`src/channel_families.json`), lido pelo
  Hub e pelo Android, e a auditoria `tools/audit_channel_classification.py`.

- Android sem servidor: addons, listas M3U e contas Xtream instalados no
  próprio aparelho, com a URL e a senha cifradas pelo Keystore, a rede da casa
  bloqueada até o usuário liberar e as legendas de addon baixadas para o cache
  em UTF-8.
- Listas do usuário: envio de arquivo `.m3u` pelo Hub, guia XMLTV (o
  `url-tvg` da lista, um endereço informado ou o `xmltv.php` da conta Xtream)
  somado ao guia do servidor, e programas anteriores (catch-up) dos canais
  com arquivo na conta Xtream, tocando pela URL `timeshift` do painel. Canal
  de lista toca como ao vivo, com o programa atual e o próximo no player.
- Lista M3U e conta Xtream do usuário, como addon. Em Configurações → Addons
  há o quadro "Sua lista ou conta": cole a URL da lista, ou o servidor, o
  usuário e a senha da conta. Canais, filmes e séries aparecem no Cinema, em
  Addons, e na busca, no Hub, no Android e na TV. A lista é relida a cada 12
  horas; a URL com a credencial fica só no servidor e some ao remover.
- Android: o celular também adiciona a lista ou a conta, na tela Addons do
  menu lateral (token do aparelho com o escopo `addons`). O card da lista
  mostra quantos canais, filmes e séries ela tem e o erro da última releitura.
- Addons que pedem configuração: o Hub não instala a URL de base de um addon
  com `configurationRequired` e oferece a página `/configure` dele, que abre no
  navegador do sistema. Addon instalado com `configurable` ganha o botão
  Configurar. A URL gerada volta por colar, pelo link `streamworks://addon?url=…`
  (Hub desktop instalado pelo pacote) ou por `#/install-addon/<url>` na PWA; o
  link só preenche o campo, e instalar continua sendo um toque.
- Android: validador do contrato de addon em Kotlin, com os mesmos vetores e
  mensagens do servidor (base do modo sem servidor).
- Android (celular): links `streamworks://addon?url=…` e `stremio://…`, inclusive
  por QR lido pela câmera, abrem a tela Addons com a URL no campo. Addon que pede
  configuração mostra "Abrir página de configuração" (navegador), e o
  configurável ganha "Configurar".
- Addons: áudio preferido (dublado ou legendado) na ordem dos streams, o
  release do episódio anterior primeiro no próximo episódio (`bingeGroup`),
  progresso por título (`addon:tipo:id`, a troca de fonte retoma do ponto) e
  "Continuar assistindo" no Cinema também sem catálogo VOD próprio. No Android,
  o botão de legenda passa pelas línguas e lembra a última.

### Alterado

- A imagem de cálculo é reconstruída a partir do `origin/main` exportado, não
  do checkout que os timers usam: com o checkout num branch de trabalho ela
  antes ficava parada. O `Dockerfile` instala as dependências antes de copiar
  o código, e um rebuild só de código caiu de 87 s para 21 s.

- CI: o job "Cobertura das linhas alteradas" confere 80% das linhas do diff
  do PR em `src/` e no renderer do Hub, com o LCOV do próprio pytest e do
  Vitest, e reprova piso de `tools/coverage/floors.json` que desce sem
  `lowered_reason` (COV-03). O job "Pisos de cobertura" do workflow noturno
  diz o componente e quantos pontos faltam.

- CI: ShellCheck 0.12.0 (a 0.12 acrescentou o SC2337, corrigido em
  `android_emulator_boot.sh` e `watchdog.sh`), Trivy 0.77.0, imagem do
  `archlinux:base-devel` atualizada, `github/codeql-action` v4.39.6,
  `actions/setup-node` v7.2.0 e dependências transitivas do `pip-audit`
  regeneradas com hash. O ambiente local também passa a usar ShellCheck 0.12.x.
- Canais: um card por canal. Edições por país (ESPN 2 do Brasil, da
  Argentina, sem país, América Latina) e cópias com código do provedor
  (`3 ESPN 2._a0u 2`, `ESPN 3-IXP`, `ESPN 5HD`) entram no mesmo card, que
  abre na edição brasileira. A família usa um padrão de logo só. No Android,
  o player escolhe edição e qualidade em vez de "Fonte 1…N", e a queda
  automática fica na mesma edição e qualidade.
- Hub (PWA e Electron) em tela de toque: chips de filtro, botões de ícone e
  "Atualizar" ganham alvo de 44 px; o mouse continua com os controles
  compactos. No celular estreito, as ações de cada categoria em Perfil descem
  para a linha de baixo em vez de reduzir o nome a reticências.
- Hub: a fileira de addon não repete o tipo quando já tem esse nome
  ("Filmes · Minha lista", e não "Filmes · Filmes · Minha lista").

### Corrigido

- Android sem servidor: uma lista removida podia voltar sozinha. A releitura em
  segundo plano gravava o registro de addons por cima da remoção feita no meio
  dela. As escritas do registro agora são uma de cada vez.

- Android 17: com a permissão de rede local do sistema negada, adicionar lista,
  conta ou addon da rede de casa falhava com "o addon não respondeu a tempo".
  Agora a mensagem diz que o Android bloqueou a rede local e onde liberar, e o
  botão da tela de Addons mostra "Rede local bloqueada pelo Android" e pede a
  permissão de novo.
- Android: o resultado de adicionar lista, conta ou addon aparece junto do
  botão tocado. Antes ficava no fim do formulário, fora da tela na conta
  Xtream.
- Erros de lista falam da lista, não de "addon", e usuário ou senha recusados
  (HTTP 401 ou 403) dizem o que conferir, no Hub e no Android.
- Hub: mensagens de erro deixaram de terminar com o código técnico, como
  "(HTTP 400)", quando o servidor já explica a falha; lista enviada como PLS,
  XSPF ou JSON deixou de aparecer como "Arquivo M3U".

- Capas e logos `http` das listas do usuário voltam a aparecer no Hub
  (ADD-17): a lista guarda a imagem, o contrato a deixa passar e o Hub pede
  pelo proxy de imagens do servidor, que só atende o que está nas listas.
  Numa conta Xtream real, os canais com logo foram de 156 para 2.075 de
  2.281.

- Fonte com fetch morto de vez não degrada mais todo daily (AUD-51): o fetch
  registra a classe da falha por fonte; erro permanente (404, 410, 451,
  arquivo vazio) por 5 dias sai do aviso de fetch, vira alerta informativo e
  proposta de arquivamento no source-health
  (`STREAMWORKS_SOURCE_FETCH_ARCHIVE=1` aplica, com a etiqueta de operador).

- Mensagens do Telegram (AUD-50): a etapa mais lenta sai como duração
  ("38m04s", não "2.284s"); com fontes novas (`config_changed`) a taxa não é
  mais comparada com a mediana das fontes antigas; apóstrofo e aspas não
  chegam mais como `&#x27;` e `&quot;`.

- Vigia de fontes em quarentena não julga mais a fonte pelos três primeiros
  hosts da playlist (AUD-49): a amostra é sorteada entre todos os hosts, com
  semente estável por dia, e o veredito é por proporção ("4/8 hosts da
  amostra respondem").

- Listas do usuário com mais de 300 mil entradas perdiam o fim: o teto por
  lista passou para 600 mil (uma conta Xtream real tem 323 mil).

- Revive automático não desfaz mais fonte arquivada pelo operador (AUD-43):
  linha `# [motivo AAAA-MM-DD] ...` só volta com `streamworks cli vault
  unretire`, que tira a etiqueta; linha ativa com etiqueta é recusada no
  carregamento e reprova o `check_sources.py`.
- Mudança deliberada de fontes não vira mais "degradação crítica" (AUD-44):
  com a configuração nova ainda sem baseline própria, pool e válidos mudando
  juntos, número de fontes mudando e taxa sem piora, o run fica em
  `warming_up` com o motivo `config_changed`, e o watchdog trata a queda como
  contexto (`IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT`,
  `IPTV_HEALTH_CONFIG_SOURCES_SHIFT_PCT`).
- Passo `funnel` do pós-publicação gravado no run-state e rotulado no Hub
  (AUD-45).
- Watchdog não manda mais linha de progresso (`[info] parse: ...`) como alerta;
  o orçamento do snapshot manda só o veredito (AUD-46).
- Números das mensagens do Telegram no formato pt-BR (`73.475`, `98,2%`) e
  linha "Programas" do VOD só com valor acima de zero (AUD-47).

- Android TV (ATV-04): a gaveta de navegação fechada não recebe mais o foco
  do controle remoto; aberta, toma o foco em "Início", prende as setas e, no
  voltar, devolve o foco ao botão de menu. A folha de ajustes do player
  (tecla MENU) abre com o foco na qualidade que está tocando.

- Defeitos achados pelo fuzzing novo (COV-15): filtro ou fonte com `\r` (ou
  outro separador que o `splitlines` reconhece) gravado pela aba de
  configuração virava várias linhas, e um pedaço `.*` descartava o catálogo;
  host com `\n` antes da porta passava na validação; URL com IPv6
  malformado derrubava a validação (erro 500) e a reescrita do manifesto no
  relay HLS; ajuste numérico infinito derrubava `runtime_settings` e NaN era
  salvo.

- Gênero do pipeline com menos ruído (CAT-04): rádio vem antes de qualquer
  palavra, o grupo da fonte que declara filme ou série vence a palavra do
  título, e luta ou automobilismo em título de VOD não faz esporte. As 27 mil
  rádios do grupo "BrightWall Technology (FM Radio)" deixam de sair como
  Ciência e nenhum filme do grupo "Filmes" sai como Esportes; a auditoria de
  cada run mede a concordância com o índice.

- Publicação no host: a playlist por país (`brasil-completa.m3u`) e os
  relatórios da raiz (`classification-audit.json`) do `post_publish.sh`
  passam a ir ao host em toda publicação. Eles ficam prontos depois do
  ponteiro, e só iam quando o run mudava, ou seja, no run seguinte.
- Hub: a sonda da origem tem prazo no renderer (15 s) e na negociação de HLS
  da origem (4 s). Uma sonda sem resposta prendia o player em "Validando
  origem", e a promessa pendente no cache prendia também a próxima abertura;
  vencido o prazo, o player tenta a próxima fonte (HUB-03).

- Android: o nome do card de um grupo com várias grafias é o mais limpo
  delas, sem enfeite nas pontas, como no Hub (CAT-08). Mostrava a primeira
  variante: "119 Caze TV", "BAND TV SPORTS", "ESPN." e "ESPN 3 *".
- Perfis de exemplo sem palavra genérica: `cultura` e `culture` saem de
  notícias e documentários, `bbc` vira `bbc news` e `bbc world`, e `vida` vira
  `rede vida`. Elas puxavam TV Cultura, Animal Planet, BBC History e o grupo
  "VIDAA" para a prateleira errada.

- Workflow `Coverage` vermelho todo dia desde 2026-12-05: a base das linhas
  alteradas era o último run verde, e um run reprovado congelava a janela
  (5456/7453, 73,21%). A base passa a ser o último run que chegou ao fim; a
  regra dos 80% vale para pipeline, Control Room, ferramentas e Hub React, e
  arquivo sem instrumentação fica fora da conta. Android e Electron saem da
  regra até COV-08/09/10, com o motivo no `floors.json`.

- Índice de canais: filme com "combate" ou "NASCAR" no nome, telejornal,
  rádio esportiva e canal de agro ou de cães saíram da aba Esportes; o grupo
  da fonte passou a valer mais que a palavra do título, e o `group-title` do
  pipeline deixou de confirmar a si mesmo. Infantil voltou a reunir os grupos
  "Canais ⫸ Infantil", "Desenhos 24h" e "ANIMAÇÕES … INFANTIL".
- Índice de canais: a ordem por país põe o Brasil primeiro e não espalha o
  mesmo país por várias seções; ESPN 2, ESPN 3 e ESPN 6 voltaram à seção
  Brasil (a fonte 4K sem país não decide mais a edição do card).
- Índice de canais: cópias do mesmo stream FAST com parâmetro de anúncio
  diferente viram uma fonte (Goal TV: 497 → 4 fontes).
- Hub: o proxy de logo aceita os logos dos cards do índice (Canal OFF, GE
  FAST e FIFA+ mostravam as iniciais); o seletor de fontes mostra a bandeira
  da edição e a saúde da fonte e não corta o nome sem reticências; o filtro de
  país separa "Sem país" de "América Latina", abre no Brasil e não soma o
  mesmo canal várias vezes em "Todos"; o cabeçalho mostra o total do servidor
  em vez de "60+".
- Runs disparados pelo bot ou pelo cron do host publicavam sem montar o
  índice de canais, e o Hub voltava ao catálogo antigo: a playlist do Brasil
  e o índice saem agora de `tools/ci/post_publish.sh`, chamado por todo run
  publicado. A imagem do pipeline se reconstrói sozinha quando o `main` anda.
- Índice de canais: Animal Planet e BBC History voltaram a Documentários
  (gênero específico do pipeline vence palavra-chave genérica de perfil); "TV
  Aliança Catarinense" deixou de ser Futebol; "XFC TV | Distro TV", "☆ Drive
  Channel 🇧🇷", "852 Stingray…" e "Fifa Plus" ganharam nome limpo e um card só.
- Hub: o proxy de logo responde no primeiro acesso sem recarregar o catálogo
  inteiro (150 s antes); o player mostra o nome do card; os filtros ficam numa
  faixa com rolagem no celular.
- Esportes no Hub e no Android: SporTV, SporTV 2 e Premiere 2 a 8 ficavam
  fora porque o teto de 600 cards enchia de canais FAST estrangeiros; agora
  a família do registro entra sempre e a edição brasileira disputa o teto
  primeiro. Golden Premiere, Universal Premiere, Paris Premiere e as rádios
  ESPN saíram de Esportes: `premiere`, `espn` e `sportv` só valem para a
  própria família, e a palavra-chave casa no começo de palavra.
- Marca sem bandeira nem carimbo no filtro Emissora ("SPORTV 3 🇧🇷" virou
  SporTV; ESPN Premium, Extra e U caem em ESPN), e rádio homônima de canal de
  TV ganhou card próprio.
- Addons: a ponte de id do IMDb para o catálogo próprio confere o ano. A
  chave do título não tem o ano, então um homônimo de outra década podia
  aparecer como fonte de um título de addon. Ano conhecido dos dois lados e
  mais de um de diferença deixa o título de fora.

### Segurança

- Site: `css-what` 8.1.0 por override no `site/package.json`, contra
  GHSA-2xp8-p559-r942, GHSA-4x64-245j-54h4 e GHSA-9j36-46c5-8qff. O `svgo`
  4.1.0 do Astro ainda pede `^7.0.0`; a 8 manteve a API que ele usa (build e
  `inlineStyles` conferidos).

## [1.23.0] - 2026-12-08

### Adicionado

- `streamworks addons check <url>` (e `python src/addon_registry.py check`):
  confere um addon sem instalar. Diz se ele instalaria, o que o StreamWorks
  ignora nele e, com uma amostra de cada recurso, quantos itens foram
  aceitos.
- O catálogo do StreamWorks como addon: um app compatível com o protocolo
  instala `https://<gateway>/catalog/addon/<token do aparelho>/manifest.json`
  e enxerga filmes, séries e canais ao vivo, com busca, gênero, ficha e
  streams. Para título com id do IMDb na ficha, o addon também responde nos
  títulos catalogados por outro addon. O painel de Aparelhos mostra a URL ao
  emitir o token.
- Título de addon com id do IMDb lista também as fontes do próprio catálogo.
  Abrir no Cinema um filme ou episódio que um addon de catálogo trouxe mostra
  primeiro os streams do VOD do StreamWorks, quando ele tem o título. Vale no
  Hub, no Android e na TV. Na ficha de um título do catálogo, "Mais fontes"
  passa a mostrar as outras cópias do mesmo título (outra qualidade ou
  áudio).

### Alterado

- Hub: as fileiras de addon no Cinema mostram o tipo ("Filmes · Cinemeta"),
  porque addons repetem o nome da fileira entre filmes e séries.

### Segurança

- O gateway não devolve mais o cookie do token de controle. Toda resposta
  JSON do Control Room o gravava, inclusive o 401 do catálogo que sai pelo
  gateway. O cookie não era aceito de volta por ali, mas não devia sair. O
  control-room deixa de gravá-lo em pedido vindo do gateway e o Caddy remove
  `Set-Cookie` de todas as rotas. Quem fixa `IPTV_CONTROL_TOKEN` deve
  trocá-lo depois de atualizar.

## [1.22.1] - 2026-12-08

### Corrigido

- Addons: uma rajada de falhas no mesmo meio minuto conta como uma. Seis
  fileiras pedidas juntas com o DNS lento pausavam um addon saudável por 15
  minutos (aconteceu com o Cinemeta no homelab).
- Addons: o servidor conecta primeiro por IPv4 e não deixa um endereço que
  não responde gastar o prazo inteiro. Em rede com IPv6 lento, cada pedido
  levava 1,2 s em vez de 0,2 s e as fileiras do Cinema estouravam o prazo.
- Addons: prazo por addon de 8 s para catálogo e ficha e 12 s para streams e
  legendas (eram 5 s e 10 s). O prazo inclui o DNS.
- Addons: `python src/addon_registry.py` gere o registro sem o pipeline
  instalado. `streamworks addons` não roda no contêiner de publicação.

## [1.22.0] - 2026-12-08

### Adicionado

- Addons: o usuário instala por URL um addon compatível com o protocolo do
  Stremio (catálogo, ficha, streams e legendas). No Hub, Configurações →
  Addons instala, ordena, habilita e remove; o Cinema mostra as fileiras e a
  busca dos addons e a ficha lista os streams por addon. Stream `url` toca no
  player; `infoHash` aparece como indisponível até existir um resolvedor. O
  servidor guarda os addons em `data/addons.db`, nunca devolve a URL e recusa
  endereço de rede interna. CLI: `streamworks addons`.
- `tools/addon_sdk/example_addon.py`: addon de exemplo que serve uma pasta de
  vídeos, para quem quer escrever um addon.
- Hub, player: legendas externas dos addons (SRT e WebVTT), com menu de
  línguas; a escolhida vale para o próximo título. Valem também para os
  filmes do Cinema próprio.
- Hub, Cinema: a ficha de um filme do catálogo próprio mostra "Mais fontes
  nos seus addons", consultando cada addon pelo id do IMDb ou do TMDB.
- Addons: streams ordenados (o que toca primeiro, da melhor qualidade para a
  pior), com selo de qualidade e de áudio. Fonte com cara de conteúdo adulto
  fica oculta.
- Android e Android TV: tela Addons no menu lateral, com os addons do
  servidor e a saúde de cada um. Com o escopo `addons` no token do aparelho,
  o celular instala por URL e os dois habilitam, desabilitam e removem.
- Tokens de aparelho: escopo `addons`, fora do padrão. No Hub, marque "Este
  aparelho pode instalar e remover addons" ao emitir o token; na CLI,
  `--scope addons`. Sem ele o aparelho continua só lendo.
- Hub: os streams de addon que tocam entram no player como fontes do mesmo
  título. O painel de fontes troca entre eles, e quando um falha o player
  tenta o próximo sozinho.
- Android e Android TV: legendas dos addons no player. O botão de legendas
  liga a primeira (português na frente).
- Android e Android TV: aba Addons no Cinema quando o servidor tem addons.
  A grade junta as fileiras, a busca consulta todos os addons, e os streams
  que tocam entram no player como fontes do mesmo título. Instalar e remover
  continua no Hub.

### Corrigido

- Addons: addon com logo em `http` deixava de instalar (caso do OpenSubtitles
  oficial); o logo agora é só descartado. Catálogo que redireciona para
  outro host (caso do Cinemeta) falhava; o redirecionamento passa a ser
  seguido, com cada salto conferido como o primeiro.
- Android e Android TV: o player não desenhava legenda nenhuma. O botão de
  legendas ligava a faixa, mas a superfície de vídeo não mostrava as falas,
  nem as embutidas no stream.
- Hub: para canal sem logo, o servidor oferecia até sete nomes de arquivo
  adivinhados no repositório público de logos, e a maioria não existe (a tela
  de Notícias fazia 85 pedidos que falhavam). Agora ele confere o nome contra
  o índice real do repositório e só oferece o que existe.

## [1.21.2] - 2026-12-07

### Adicionado

- Hub desktop: Cinema e guia de programação vindos do servidor. O Hub lê os
  dois pela mesma URL privada da playlist remota (`/p/<token>/api/vod/*` e
  `/p/<token>/api/guide` no gateway), sem credencial nova e sem baixar o banco
  de VOD. Sem servidor configurado, ou com ele fora do ar, segue o que há na
  máquina.

### Alterado

- Cinema: conteúdo adulto só aparece quando o gênero é escolhido de
  propósito. A lista é alfabética, e esses títulos abriam a primeira tela no
  Hub e na TV.
- Hub, Cinema: o mesmo título vindo de várias fontes aparece uma vez na
  grade, como no app Android.
- Hub, Operações: o painel do servidor remoto deixa de se chamar
  "DigitalOcean".

### Corrigido

- Hub: no primeiro uso o catálogo ficava vazio até reabrir o app, porque as
  categorias eram lidas uma vez, antes de a playlist remota chegar. O Hub
  passa a acompanhar o catálogo do backend e também pega o de cada dia sem
  reiniciar.
- Proxy de logos: as capas do TMDB e os logos dos favoritos, recentes e
  "continuar assistindo" levavam 403 por não estarem no catálogo de canais.
- Gateway: o dashboard (`/p/<token>/dashboard/*`) respondia 403 desde o
  `cap_drop: ALL`, porque `data/` é 0700 no host. O Hub mostrava "Status
  remoto indisponível". O gateway ganha só `DAC_READ_SEARCH`.
- Guia: programa fictício de guia sem dados ("No Data") não aparece mais como
  "Agora No Data".
- Hub, Cinema: logo em `http://` de série era barrado pela CSP e enchia o
  console de erros.

## [1.21.1] - 2026-12-07

### Alterado

- Dependências: Gradle 9.9.3 no wrapper do Android; ESLint 10.16.0 e PostCSS
  8.5.34 no Hub (só desenvolvimento).
- Android: o build debug passa a usar o pacote `com.streamworks.android.debug`
  ("StreamWorks Dev") e convive com o release no mesmo aparelho, cada um com
  os próprios dados e o próprio token de aparelho. Antes, release e debug
  disputavam o mesmo pacote com assinaturas diferentes, e trocar de um para o
  outro exigia desinstalar e perder favoritos, histórico e token. O runner de
  instrumentação agora é `com.streamworks.android.debug.test`.

### Corrigido

- Hub web (PWA): abria em branco quando o documento de preferências trazia um
  canal sem `logo`, o que acontecia assim que o app Android sincronizava um
  canal sem logo. O Hub completa os campos que faltam, e o Android passa a
  enviá-los sempre.
- Hub desktop: a sincronização da playlist remota recusava respostas acima de
  64 MiB e ficava com a playlist antiga. A `functional.m3u` publicada tem
  86 MB; o teto passa a 256 MiB.
- Publicação: o snapshot do VOD (`manifest.json` e `vod.db`) vai para o host
  antes do ponteiro, em toda chamada. Antes só o ponteiro era copiado, junto
  com o próximo snapshot linear: o VOD levava horas para aparecer e o
  control-room o servia pelo caminho de reserva, sem conferir o hash.
- Watchdog: na máquina de cálculo, o job auxiliar "reagendado" nunca rodava,
  porque o processo em segundo plano morria com o contêiner. O relançamento
  passa a ser feito pelo `laptop_job.sh`.
- Watchdog: linhas de progresso das bibliotecas ("[info] parse: ... 100,000
  entradas lidas...") deixam de virar aviso no Telegram.
- Bot do Telegram: em run agendado longo, o andamento passava a mostrar
  "Preset: detectando…" e perdia o tempo total quando o cabeçalho saía da
  cauda do log. Os dois vêm agora do estado do run.

- Android: "Testar conexão" pedia `/api/status`, que o gateway não expõe, e
  respondia HTTP 404 pelo homelab mesmo com tudo funcionando. Agora pede o
  manifesto do catálogo com o token do aparelho e diz se o servidor liberou
  ou recusou o aparelho.

## [1.21.0] - 2026-12-06

### Adicionado

- Android TV: as teclas `INFO` e `GUIDE` abrem o painel do canal no player,
  com categoria, qualidade, fonte, posição na lista e o programa de agora e o
  seguinte. O guia vem do servidor por `/catalog/api/guide`, que pelo gateway
  exige o bearer do aparelho, como o Cinema e as Estatísticas.
- Android TV: teclado do próprio app na busca do catálogo e do Cinema. Em
  caixas sem teclado Leanback o teclado de toque do sistema não se opera pelo
  D-pad, e não havia como digitar com o controle.
- Pipeline: `STREAMWORKS_EPG_URLS` no `.env` do host acrescenta guias XMLTV
  (URLs separadas por espaço) sem gravar a credencial em arquivo de `config/`.
  Eles entram no grupo `env`, fora dos perfis que escolhem `epg_groups`.

- Planejamento: desenho da plataforma de addons
  (`docs/architecture/addons.md`) e épico ADD-00 com 14 tarefas: addons por
  URL em protocolo compatível com o do Stremio, listas M3U e contas Xtream do
  usuário, servidores remotos, debrid e motor de torrent no servidor. Nada
  disso está implementado.

- Android: tela Estatísticas (último run, histórico, etapas e saúde das
  fontes, só leitura) no lugar de Operações; o app não dispara mais operações
  do pipeline nem guarda token de controle.

- Gateway: o app lê o Cinema (`/catalog/api/vod/*`) e as Estatísticas
  (`/catalog/api/stats`) pelo mesmo endereço do catálogo. Pelo gateway essas
  rotas exigem o bearer do aparelho (o Caddy grava `X-StreamWorks-Gateway`),
  porque os títulos de VOD trazem URLs de stream com credencial da fonte; na
  LAN o Hub continua lendo sem token.

- Operação: o pipeline pode rodar numa máquina de cálculo e publicar num host
  separado. `deploy/docker/compose.laptop.yml` e os timers do systemd do
  usuário (`deploy/systemd/laptop/`) disparam os jobs por
  `tools/ci/laptop_job.sh`. `tools/ci/publish_to_host.sh` leva o snapshot ao
  host com rename atômico e troca o `current.json` por último. Desde
  2026-12-05 o laptop calcula e o homelab só publica.
- Pipeline: `IPTV_DAILY_VOD=0` deixa o daily só linear. O normalize ignora o
  VOD separado no merge, o snapshot não copia mais o inventário VOD e o
  `vod-merged.m3u` vai para `current/`. O job semanal de VOD roda
  `normalize --vod-only` antes de validar. Em 2026-12-05 o VOD era 3,5 M das
  3,95 M entradas do daily.
- Android TV: player operado pelo controle remoto. OK mostra os controles,
  cima/baixo e CH+/CH- trocam de canal com um banner, esquerda/direita
  buscam no VOD (segurar acelera), Menu abre os ajustes e as teclas de mídia
  funcionam. Girar a tela e os sliders de brilho e volume somem na TV.
- Android TV: herói em layout de TV no topo da tela inicial, com foco inicial
  em "Assistir", margem de overscan e confirmação antes de sair pelo voltar.
  Nas caixas fracas (tier `LOW`), o destaque não troca sozinho.
- Android 7.x: as raízes ISRG X1 e X2 da Let's Encrypt vêm embarcadas no
  app, e servidores com certificado Let's Encrypt (inclusive o
  `tailscale serve`) passam a conectar. Certificado recusado tem mensagem
  própria.

### Segurança

- Playlists: o cabeçalho `url-tvg` e as linhas `# EPG:` não levam mais guia
  com credencial na URL (usuário e senha, `password=`, `token=` e afins), venha
  ele de `config/epgs.local.txt` ou de `STREAMWORKS_EPG_URLS`. Antes a conta do
  guia saía junto com a playlist. O guia do Hub e do app (`/api/guide`) segue
  usando esses guias, porque quem os baixa é o servidor.

### Corrigido

- Guia (`/api/guide`): montar o índice com as 60 fontes XMLTV levava cerca
  de 15 min com um núcleo do homelab preso, porque as datas de todos os programas eram
  convertidas com `strptime` antes de saber se o canal interessava. O canal
  agora é decidido primeiro e as datas têm caminho rápido: 273 s de CPU viram
  32 s na máquina de desenvolvimento. Os downloads saem quatro por vez.
- Guia: canal sem `tvg-id` idêntico ao do XMLTV casa pela chave normalizada do
  id ou do `display-name`. Com o catálogo de 2026-12-06, as entradas com guia
  passaram de 6.542 para 9.837.
- Guia: quando todos os guias falham, a nova tentativa vem em 15 min, não em
  6 h.
- Guia: o índice passa a ser montado na máquina de cálculo (job `guide`, a
  cada 6 h) e publicado em `data/guide/index.json.gz`. O host de publicação só
  carrega o arquivo: mesmo com o parse mais rápido, o Phenom do homelab levava
  13 min para montá-lo. Sem arquivo recente, o control-room monta sozinho.
- Bot do Telegram: `/agenda` e o "Próximo agendado" mostravam o cron do
  contêiner (daily à 00:00), mas na máquina de cálculo quem agenda são os
  timers do systemd (daily às 04:00). `laptop_job.sh` grava a agenda real em
  `data/run-state/schedule.json`.
- Bot do Telegram: run morto sem estado final (queda de energia, disco
  removido) ficava "running" para sempre e ninguém era avisado. O bot fecha o
  run como `interrupted` e manda um aviso.
- Site: caminho ou variável longa em `code` no meio do texto empurrava a
  página para o lado no celular em quatro páginas da documentação.
- Bot do Telegram: `/logs` com muitas linhas perdia as mais novas no corte de
  4096 caracteres; botão de quarentena ou bloqueio com nome acima de 64 bytes
  era cortado e falhava; toque em botão de mensagem antiga executava a ação e
  não respondia; `/catalog` mostrava "Modo: ? (?)" sem o ponteiro ativo.

- Android: no tier `LOW` (caixas de 1 GB) o placeholder de carregamento é
  uma cor sólida; o brilho animado redesenhava cada cartão a cada quadro
  enquanto o catálogo carregava.
- Testes: lógica do guia, do teclado da TV e a decodificação completa das
  estatísticas cobertas na JVM. O Android unitário tinha caído para 22,11%,
  abaixo do piso de 22,4% do workflow `Coverage`.
- Android: as iniciais de reserva do logo ignoram palavras que começam com
  pontuação ("ESPN (1080p)" aparecia como "E(") e a contagem de variantes
  diz "1 fonte" em vez de "1 fonte(s)".
- Android: o chip "Todos" mostrava a soma das categorias (83066), que conta
  várias vezes o canal presente em mais de uma; agora mostra o mesmo número
  do cabeçalho (46006). Na tela inicial, Esportes, Notícias e Filmes não
  repetem mais os canais da fileira "Em Destaque".
- Android: a falha de reprodução mostra um texto curto ("A fonte respondeu,
  mas não entregou vídeo") em vez da mensagem crua do ExoPlayer com a lista
  de extratores. O código do erro continua no log de diagnóstico.
- Android TV: o voltar não fechava o player, nem na tela de erro, e o D-pad
  não chegava aos controles nem aos botões de erro.
- Android TV: caixas de 1 GB fechavam por falta de memória ao baixar o
  catálogo publicado. Os pedaços agora são lidos em streaming, e o app pede
  `largeHeap`.
- Android TV: a tela "Conexões" não recebia foco, e não era possível
  configurar o servidor só com o controle.
- Android: com o servidor configurado fora do ar, o app esperava até 60 s
  por chamada e depois reconstruía o catálogo das fontes embarcadas, com o
  indicador girando. Agora ele avisa "Sem servidor · catálogo local de
  <data>" em segundos e oferece "Tentar de novo".
- Control-room: o catálogo do app tem orçamento garantido na montagem. As
  prateleiras nomeadas entram completas, cada canal leva no máximo 4 fontes
  (`IPTV_MOBILE_CATALOG_MAX_VARIANTS`) e a prateleira "todos" entra em ordem de
  qualidade até 40 MiB (`IPTV_MOBILE_CATALOG_BUDGET_MIB`). O run de
  2026-12-05, com 134 mil canais, gerava 144 MiB, e o Android recusava o
  catálogo inteiro. O catálogo completo continua no Hub.

- Pipeline: o merge deixa de guardar o VOD em memória. Cada entrada VOD é
  identificada no próprio merge e gravada em `vod-merged.m3u`, ao lado do
  `master.m3u`, com dedup por hash de 8 bytes; o normalize lê os dois
  arquivos. Em 2026-12-02 três runs no homelab morreram por OOM (`rc=137`)
  com 1,57 M e 3,89 M entradas, 92% delas VOD. O `master.m3u` passa a trazer
  só os canais lineares, e o VOD fica com o primeiro representante visto
  (o linear mantém o ranking por completude). `IPTV_MERGE_SPLIT_VOD=0`
  restaura o caminho anterior.
- `Entry` usa `slots`, o que reduz a memória por entrada.
- Hub: `minimatch` fixado em `^11.0.10` (GHSA-3924-r96c-gp9w). O
  GHSA-c6wh-w8c3-cv3g do `glob@7.2.3` fica como exceção em
  `apps/hub/osv-scanner.toml`, com prazo até 2027-03-05: só o build do
  instalador usa o glob 7 (asar e rimraf), e a única correção é a 14.0.6,
  cuja API quebraria o empacotamento.

### Alterado

- Saúde do catálogo: o aviso de falha de fetch passa a valer só pela
  proporção, a partir de 3% das fontes. Antes bastavam 3 falhas em número
  absoluto, e com cerca de 1,8 mil fontes o catálogo aparecia "degradado" todo
  dia no Hub, no bot e no watchdog. O crítico continua em 3 falhas e 10%.
- Bot do Telegram: o andamento de um run é uma mensagem só, editada a cada
  10 min, em vez de uma mensagem nova por atualização (eram cerca de 80 por
  dia). O aviso de processo sem avanço continua sendo mensagem nova.

- Android: Cinema refeito para TV e celular. Grade de pôsteres com rolagem
  contínua, ficha com fundo, sinopse e "Assistir" já focado, episódios sem
  repetir o nome da série, título repetido entre fontes uma vez só. Na TV o
  foco entra na tela, volta ao pôster ao fechar a ficha e ao botão de busca
  ao fechar a busca; o voltar do player retorna à ficha. Controles do player,
  gaveta e telas novas respeitam a margem de overscan da TV.
- Android: os selos de qualidade e de fontes não cobrem mais o logo do
  cartão; a variante aparece como "Fonte 1", "Fonte 2" em vez do id da fonte,
  e o histórico e os favoritos não mostram o id da fonte como subtítulo.

- Android TV: na caixa MXQ (Mali-400, 1 GB) a tela inicial abre em 1,8 s em
  vez de ~17 s. O app lê primeiro um recorte de 30 canais por categoria
  (`catalog-home.json`) e o catálogo completo em segundo plano. Quando o
  servidor responde 304, o cache de 41 MiB não é mais regravado a cada
  abertura. O cartão da TV tem 216 dp (5 por fileira) e não compõe efeitos
  de toque. O p90 da rolagem pelo controle caiu de 52 para 33 ms.

- Android TV: rolagem pelo controle mais leve na caixa de 1 GB (Mali-400).
  No tier `LOW` o fundo do app, o véu do pôster e o fundo do herói viram
  cor sólida. O cartão de canal da TV tem 180 dp, sem recorte arredondado,
  sem botão de favorito e sem linha de subtítulo. Na caixa MXQ, o tempo de
  GPU por quadro caiu de 22 ms para 11 ms no p50 e os quadros lentos de
  100% para 48%.
- Android TV: cada fileira lembra o último cartão focado (`focusRestorer`);
  voltar a ela pelo D-pad devolve o foco a ele. No tier `LOW` os logos usam
  RGB_565 quando não têm transparência e o cache de memória do Coil fica em
  15% do heap.

- Cobertura do backend (`src/`) em 100% de linhas e branches. Os testes novos
  conferem o efeito de cada ramo (log, estado, arquivo, resposta HTTP). Os
  ramos que nenhuma entrada alcançava saíram do código, cada um com um
  comentário que explica por quê. O piso do CI continua em 93%.
- Cobertura de todos os componentes medida e publicada: `COVERAGE.md` com o
  estado real (pipeline, Control Room, `tools/`, Hub React, Electron,
  Android, relatório estático), coletores em `tools/coverage/`, workflow
  noturno `Coverage` com relatório, badges no GitHub Pages e pisos por
  componente com catraca de 80% nas linhas alteradas.
- Planejamento versionado em `.tasks/` (roadmap, sprints, épico `COV-00` com
  as lacunas de cobertura e os testes reais do app completo), validado por
  `tools/tasks_check.py` no CI, e skill `streamworks-test-coverage` para
  qualquer agente.

## [1.20.0] - 2026-12-01

### Adicionado

- Identidade visual: media kit em `assets/brand/` (ícone, símbolo, símbolo em
  uma cor, logo horizontal claro e escuro, banner e imagem de
  compartilhamento) e o guia `docs/reference/brand.md`, com cores, tipografia
  e regras de uso.

- Hub, Configurações: Fontes, Filtros e Hosts bloqueados viram listas de
  itens. Cada item mostra estado, motivo, data e, nas fontes, a taxa de
  sucesso do último run.
  - Busca, filtro por estado, ordenação e paginação.
  - Card de edição com ajuda e validação em cada campo.
  - Ações: adicionar, ligar ou desligar, quarentena, liberar e apagar (com
    confirmação e desfazer).
  - As mudanças valem no próximo run e no próximo comando do Telegram, sem
    deploy, e ficam registradas em `data/config_audit.jsonl`.
- API `GET`/`POST /api/config-items` para as três listas.

- Hub: página **Playlists** (menu lateral, `#/playlists`) com as playlists
  publicadas por seção, busca, contagem de canais, botão de copiar link e de
  baixar o `.m3u`.

- Página de playlists na API (`GET /api/playlists`): todas as playlists
  publicadas agrupadas por seção, com o número de canais e o link pronto para
  player externo.
- Playlists por conteúdo para o mundo todo (Esportes, Filmes e séries,
  Infantil, Música, Documentários, Religiosos) e por idioma (Espanhol, Inglês),
  agrupadas por país.
- Fontes FAST Xumo, Vizio WatchFree+ e TCL tv+ (via apsattv.com) na config do
  homelab, depois de amostra pelo egress de produção.

- Varredura de segredos no gate (`secrets`): TruffleHog em cada commit novo,
  reprovando credencial verificada no provedor, e Gitleaks na árvore do commit
  com exceções estreitas em `.gitleaks.toml`; o Gitleaks também roda no
  `pre-commit`.
- zizmor no job `ci-config` (injeção de template, credencial persistida, pins e
  cooldown do Dependabot), OSV-Scanner na auditoria e o job `docker-deps`, que
  instala as dependências da imagem Docker com `--require-hashes` em todo PR.
- CodeQL também para Kotlin (app Android, compilado no próprio job) e envio do
  grafo resolvido do Gradle ao GitHub (`dependency-graph.yml`), para alertas de
  dependências transitivas do Android.

### Segurança

- Selo OpenSSF Best Practices no nível *passing* (projeto 17369), com as
  respostas dos 67 critérios versionadas em `.bestpractices.json`.

- Fuzzing com Atheris (`fuzz.yml`, `tools/fuzz/`) dos parsers de M3U, de
  fontes, de headers de playback e de slugs: em PR que toca esses módulos e
  toda semana.
- Ruleset do `main` endurecido: commits assinados, branch atualizado antes do
  merge, revisões antigas descartadas a cada push e bloqueio por alerta alto
  do CodeQL. Actions sem SHA passam a ser recusadas pelo repositório, e o CI
  de fork exige liberação do mantenedor.

- Android: versões corrigidas fixadas em todos os pontos onde guava, Bouncy
  Castle, jose4j, jdom2, commons-lang3 e httpclient chegavam por dependência
  transitiva. Isso fecha 8 alertas do Dependabot (1 crítico):
  - no APK: a guava 33.3.1-android trazida pelo `media3-common` (agora
    33.8.0-android);
  - no classpath de build do AGP;
  - no `androidLintTool`.

- Hub: `tar` fixado em `^8.0.4` via `overrides`. O `tar@7.5.23`, que o
  electron-builder puxa por `app-builder-lib`, tem o GHSA-25mm-r35j-6hgm
  (high: `UnpackSync` não termina depois de uma entrada com falha). A correção
  só existe a partir da 8.0.0.

- `cross-spawn` 7.1.2 no lock do Hub (GHSA-ghv9-86vm-4v8m, injeção de comando ao
  executar `.bat` no Windows; vem do `electron-builder` e do ESLint). A 7.1.2
  corrige também a regressão da 7.1.0 com batch files achados no `PATH`.
- `/api/play` só aceita URL `http`, `https`, `rtmp`, `rtmps` ou `rtsp`, e o mpv
  recebe a URL depois de `--`: antes, um valor como `--script=...` virava
  opção do player e um caminho local era aberto.
- `/api/kodi/*` recusa `list_path`, `source` e `source_root` (HTTP 400): a
  origem dos addons vem só de `STREAMWORKS_KODI_BUILD_ROOT`, e a API exposta na
  LAN deixa de instalar `.so` de caminho arbitrário. A CLI mantém os caminhos.
- `Origin` com caractere de controle deixa de ser ecoado em
  `Access-Control-Allow-Origin` (header injection).
- O catálogo VOD (`vod.db`) é gravado com permissão `0600`: as URLs podem
  carregar credencial do provedor.
- O Hub grava a trilha de eventos conferindo o limite no mesmo descritor da
  escrita (sem corrida entre `stat` e `append`) e tira quebra de linha do erro
  de upstream antes de logá-lo.
- Scripts de CDN do relatório estático e do organograma com versão fixa e SRI
  (`hls.js` 1.7.4, `chart.js` 4.6.2, Mermaid 11.17.2); o organograma desenha os
  diagramas com `mermaid.run` e monta a mensagem de erro por `textContent`.
- `minimatch` 11 forçado dentro do electron-builder (GHSA-g3hv-75wg-m249).
- Dependências Python distribuídas (runtime portátil e imagem Docker) e o
  pip-audit do CI instalam só por hash; `cffi` e `pycparser`, que ficavam fora
  dos pins da imagem, entraram no fechamento. A imagem base do Dockerfile é
  pinada por digest e o `pip install --upgrade pip` sem versão saiu.
- `actions/checkout` sem credencial persistida em todos os workflows e
  `cooldown` de 7 dias em todos os ecossistemas do Dependabot.
- Documentação sem o nome do tailnet Tailscale.

### Alterado

- CI: o auto-merge (`automerge.yml`) vale por padrão para todo PR do
  mantenedor e do Dependabot; antes cobria só os grupos de dev do Dependabot.
  Com o secret `AUTOMERGE_TOKEN`, o merge volta a disparar os workflows do
  `main`.

- README refeito: proposta em uma frase, telas reais do control room,
  instalação por plataforma, diagrama do pipeline e aviso legal.

- Hub, aba Ajustes: busca por nome ou chave, grupos recolhíveis com a
  contagem de ajustes, interruptores no lugar das caixas de seleção e a
  origem de cada valor (definido aqui, herdado do `.env` ou padrão do código).

- Control-room (`/`): página raiz refeita.
  - Novas seções: Visão geral (run, saúde, funil, tempo por etapa e falhas),
    Canais, Playlists, Fontes, Performance e Histórico.
  - A biblioteca vem de `/api/channels`, com busca, categoria e paginação, em
    vez dos 42 mil canais embutidos.
  - O `index.html` caiu de 59 MB para cerca de 1,2 MB; a primeira carga, de
    4,9 s para 0,55 s.
  - No celular, as tabelas viram cartões e nada estoura a largura.
  - mpv e Kodi só aparecem onde existem.
  - Saiu a exportação de seleção em lote para M3U.

- Dependências: Compose BOM 2026.11.01 e mediarouter 1.9.0 (o app passa a
  compilar contra a API 37.1, `targetSdk` segue 37), AGP 9.5.3, Gradle 9.9.2,
  Electron 45.5.0, lucide-react 1.84.0, PyYAML 6.0.4, Ruff 0.17.6 e mypy 2.4.1
  no pre-commit.

- Repositório, issues e releases migrados do GitLab para o GitHub
  (`github.com/bernardopg/streamworks`), agora público. O CI passou a rodar no
  GitHub Actions hospedado: gate `CI ok` em PR e no `main` (mesmos jobs do
  GitLab CI, incluindo o smoke do emulador Android com KVM), auditoria semanal,
  CodeQL, dependency review e OpenSSF Scorecard. A release por tag reaproveita
  o gate inteiro, assina APK/AAB e `SHA256SUMS`, gera atestação SLSA, publica a
  GitHub Release e atualiza o AUR; `workflow_dispatch` ensaia tudo sem
  publicar.
- Dependabot substitui o Renovate, com os mesmos agrupamentos e auto-merge só
  para patch/minor de ferramentas de desenvolvimento.
- O `PKGBUILD` do AUR baixa o AppImage e a assinatura da GitHub Release; as
  releases v1.13.0 a v1.15.0 foram copiadas do espelho público do GitLab com
  os mesmos arquivos.
- Secrets de release ficam no ambiente `release`, liberado só para tags
  `v*.*.*` e para o `main`.

### Removido

- GitLab CI (`.gitlab-ci.yml`, `.gitlab/`), Renovate, poda de releases do
  Package Registry (`tools/ci/prune_releases.py`) e o GitLab Runner Docker
  local (serviço `gitlab-runner`, `tools/docker/setup_gitlab_runner.sh`).
  `tools/ci/host_ci_cleanup.sh` virou `tools/docker/host_cleanup.sh`, só com a
  limpeza de imagens do backend.

### Corrigido

- Ícone do app: o mestre era um PNG de 1254×1254 com o quadrado arredondado
  de 1080×1178 px, mais alto que largo e fora do centro, e todo tamanho
  herdava o defeito. O mestre agora é um SVG quadrado
  (`assets/brand/streamworks-icon.svg`), e cada tamanho é rasterizado do vetor.
  - De 16 a 24 px o ícone usa uma versão simplificada (moldura e play).
  - iOS e PWA *maskable* usam a versão até a borda, sem tile dentro de tile.

- Docker: os contêineres rodam com `ulimits.core: 0`. O ffmpeg do probe recebe
  SIGSEGV de streams quebrados como resultado esperado. Com core dump
  habilitado, cada crash ia para o systemd-coredump do host (1.074 dumps em 14
  dias), o que escondia crashes reais no diagnóstico do host.

- Control-room (`/`): mpv, Kodi e o estado do servidor nunca funcionavam.
  As funções estavam entre parênteses e nunca eram definidas, e o topo dizia
  "online" mesmo sem servidor.
- Control-room (`/`): a taxa de validação usava todos os candidatos como
  denominador (37,85%). A página agora mostra o sucesso dos avaliados (81,9%).

- Hub: cada aba de Operações tem URL própria (`#/operations/kodi`...), e
  Debug, Configurações e Perfil voltam para a mesma tela ao recarregar; antes
  o link que o próprio menu gerava abria Operações.
- Hub: o submenu de emissoras mostra as 12 maiores de cada tipo com "Mostrar
  mais"; em "Todos os canais" ele renderizava 14 mil botões.
- Hub no celular: o número de canais não é mais cortado ("17,9 …"), as abas
  de Operações não quebram em duas linhas e o favorito e o seletor de fontes
  dos cards ganharam área de toque de 44 px.
- Hub: os cards deixam de mostrar o nome interno da fonte (`br-tenori…`);
  ele fica no tooltip e no seletor de fontes do player.
- Playlists publicadas reorganizadas: títulos no padrão "Seção · Recorte"
  (`Brasil · Esportes`, `México · Todos os canais`), seção em cada perfil e
  recorte pela classificação do catálogo. "Brasil · Esportes" passa de 22 para
  175 canais, "Brasil · Infantil" de 4 para 71 e "Peru" de 2 para 384 na
  playlist de 01/12. Os slugs não mudam.
- O título dos canais nas playlists deixa de carregar o nome interno da fonte
  (`Zee News • Esportes • disc-sportlive18-readme-raw-001`); ele continua no
  atributo `iptv-source`.
- O proxy de logos busca o arquivo cru de logos publicados como página do
  GitHub (`github.com/.../blob/...`), que antes davam 502.
- Conexões HTTP ociosas saem do pool em 2 s (`IPTV_HTTP_KEEPALIVE_SECONDS`;
  `0` fecha cada socket). O teto de conexões do aiohttp conta só as em uso, e
  as ociosas em keep-alive ficavam 15 s abertas: no preflight da full de
  01/12 o homelab teve até 611 conexões TCP estabelecidas com teto de 48, cada
  uma ocupando a NAT do roteador.
- Auto-block de hosts e quarentena de fontes não agem mais sobre evidência de
  validador sobrecarregado. Com 56 workers em 2 núcleos, os dailies de 24 a
  30/11 tiveram 40-74% de falhas transitórias (8-17% no laptop); o auto-block
  bloqueou por 14 dias ~30 hosts saudáveis (FAST da Roku, Tubi, sofast,
  MediaTailor) e o source-health quarentenou fontes boas, o que cortou os
  candidatos pela metade. `tools/ci/evidence_guard.py` lê a fração transitória
  dos últimos 3 runs e, acima de 35% (`IPTV_EVIDENCE_MAX_TRANSIENT_PCT`), os
  dois jobs só relatam. `STREAMWORKS_SOURCE_HEALTH_APPLY=0` força o mesmo
  modo no source-health; o revive continua. O resumo do auto-block em modo
  relatório deixa de dizer que bloqueou.
- Os jobs do `scheduler` e do `pipeline-runner` passam a respeitar o
  `environment:` do compose, inclusive o `compose.override.yml` do host. O
  cron inicia cada job com ambiente limpo e os wrappers releem o `.env`, então
  o override nunca valia: no homelab (2 núcleos) os dailies seguiam com 56
  workers e 224 conexões em vez de 24 e 48, os timeouts subiram de ~4 mil para
  ~25 mil por run e a playlist publicada caiu de ~38 mil para ~11 mil streams.
  Na subida, `tools/ci/container_env.py` grava as chaves que o compose
  sobrescreve, e `tools/ci/load_env.sh` as reaplica depois do `.env`.
- Watchdog: o alerta "Saúde do catálogo CRÍTICA" saía como aviso, porque o
  cron roda sem `LANG` e o bash, em locale C, não converte "Í" para minúscula.
  O crontab passa a definir `LANG=C.UTF-8`, e a classificação também aceita a
  forma sem conversão.
- Watchdog: queda de 30% ou mais da playlist publicada sempre gera alerta
  crítico. A comparação pela mediana acompanha uma degradação que já dura
  alguns runs: em 26/11 a playlist caiu de 37.803 para 11.100 streams e o
  vigia comparativo viu só -3,1%.

## [1.15.0] - 2026-11-16

### Adicionado

- Token por aparelho (`swd_`, escopos `catalog` e `preferences`, revogável):
  o Android lê o catálogo publicado e sincroniza favoritos e recentes com o
  Hub pelo gateway. Gestão em `streamworks device-token create|list|revoke` e
  na aba Aparelhos do Hub; o arquivo guarda só o SHA-256 do token.
- Trava de publicação do VOD: queda acima de `IPTV_VOD_MAX_DROP_PCT` (50%)
  contra o catálogo no ar mantém o snapshot anterior e avisa no Telegram
  ("Pipeline VOD retido"). Se o run seguinte cair de novo, a queda é
  publicada; `IPTV_VOD_FORCE_PUBLISH=1` força uma publicação manual.
- Triagem de fontes (`streamworks source-triage`): decide corrigir, pôr em
  quarentena, revisar ou manter por fonte, com contribuição exclusiva e efeito
  projetado. Fontes descobertas ganham quarentena com TTL que dobra por
  reincidência.
- Jobs auxiliares registram estado em `data/run-state/aux-<job>.json`; o
  watchdog avisa e relança o job adiado pelo lock.
- `streamworks report-series` lê relatórios quentes e arquivados (`.tar.gz`);
  a estabilidade de 30 dias deixa de encolher para sete dias.
- Webhook opcional `STREAMWORKS_ALERT_WEBHOOK_URL` quando o próprio Telegram
  cai; `Retry-After` do 429 passa a valer sobre o backoff.

### Alterado

- Imagem Docker em `python:3.14.10-slim-trixie` (ffmpeg 7.1, Tor 0.4.9.15) com
  `MALLOC_ARENA_MAX=2`.
- Hub: Electron 45, ESLint 10 com `eslint-plugin-react-hooks` 7, Vite 8.3,
  Vitest 5.1, jsdom 31 e rodada de dependências. Android: Gradle 9.9.1,
  AGP 9.5.1, `play-services-cast-framework` 23.
- CI: Node 26 no Hub, JDK 27 no Android (bytecode segue em JVM 26),
  cmdline-tools 22.0 (o 23.0 troca o `sdkmanager` por um CLI baixado em
  tempo de execução e com telemetria), Python 3.11.18 no piso da matriz e
  imagens com digest novo. O smoke do emulador Android roda sozinho e
  bloqueia o merge em todo MR que toca Android ou CI.
- Retenção: `raw` fica 7 dias e `merged`/`normalized` dois dias (29 GB caem
  para ~8 GB). Retenção às 06:00 e source-health às sextas 06:15, depois do
  daily.
- Perfis aceitam qualquer fonte que entregou o stream (`source_aliases`) e
  ganham contrato `min_entries`/`optional`.
- `catalog.db`: removidos dois índices que duplicavam chaves (~790 MiB a menos
  e uma escrita de índice a menos por resultado de validação).
- Cobertura: pipeline em 96% e Hub em 90%, com pisos novos no Vitest.

### Corrigido

- Probe ffmpeg: `-threads 1` passa a ser opção de entrada. Depois do `-i` ele
  só limitava a saída, os decoders abriam várias threads e estouravam o
  `prlimit` de 640 MiB; streams bons viravam inválidos.
- `catalog_verify` não quebra mais com um `current.json` válido que não é
  objeto.
- Python 3.14: `HTTPError` do polling do Telegram e conexões SQLite da triagem
  eram deixados abertos.
- Patch SOCKS recarregado corretamente, EPGs do iprtl e timeout do Gradle.
- Logos BR: 102 aliases exatos e sufixos de formato (`-tv`, `-hd`) deixam de
  virar país.

## [1.14.0] - 2026-11-02

### Adicionado

- Hub: troca de canal no player (`PageUp`/`PageDown`, `ChannelUp`/`ChannelDown`
  e botões) seguindo a lista da tela, `Backspace` volta ao último canal,
  mini-player no canto com a biblioteca navegável e Picture-in-Picture.
- Guia "agora / a seguir" no card e no player, lido em streaming dos XMLTV de
  `config/epgs.txt` (`/api/guide`, índice em memória atualizado a cada 6 h).
- Favoritos, recentes e "continuar assistindo" persistidos no backend
  (`/api/preferences`, exige o token de controle), compartilhados entre o
  Electron e a PWA. Favoritos passam a usar a chave do grupo; os da v1 são
  migrados e resolvidos para o grupo atual (`/api/channel-groups/lookup`).
- Cinema retoma filmes e episódios de onde pararam e mostra o progresso.
- Janela do desktop lembra tamanho, posição e maximizado; o padrão sobe de
  980×760 para 1280×800 (cabia abaixo do breakpoint do menu lateral).
- PWA no iPhone e iPad: Picture-in-Picture numa aba do Safari (automático ao
  sair do app a partir da tela cheia nativa; o app da Tela de Início não tem
  PiP no iOS e o player avisa), tela cheia nativa e AirPlay pelo HLS nativo; autoplay bloqueado toca
  mudo com "Ativar som". Barra de abas inferior no celular, grade em 3 colunas
  (5 deitado), seletor de fontes e filtros como folha inferior, menu lateral em
  trilho de ícones no iPad em pé e campos sem zoom do Safari.

### Alterado

- Hub: início com "continuar assistindo", recentes e favoritos; plataformas
  viram uma faixa compacta. Cinema com hero compacto, abas vazias ocultas e os
  mesmos filtros do Ao vivo. Clique no card toca a melhor fonte (a escolha de
  fonte fica no botão secundário e na gaveta do player, com fontes de mesmo
  nome numeradas). Player sem Content-Type/HTTP no cabeçalho e com a resolução
  real. País do sistema primeiro na grade, uma busca global, ícones Lucide no
  lugar de glifos e contraste AA nos textos secundários.
- Desempenho do Hub: o boot carrega só a categoria aberta (antes, as 12, cerca
  de 3,6 MB de JSON); `compact=1` em `/api/channel-groups` reduz a página de
  Esportes de 436 KB para 157 KB (14 KB com gzip); o probe do stream fica em
  cache por 3 min e é antecipado no hover do card; o poll de 10 s não redesenha
  mais a grade; o renderer sai minificado (`index.js` de 1,07 MB para 492 KB).
- Control Room: JSON grande e assets da PWA com gzip; assets com hash usam
  `Cache-Control: immutable`.
- Control Room fala HTTP/1.1 com keep-alive (fecha em proxies de mídia e
  respostas sem tamanho) e guarda os ffprobe do transcode por 10 min.

- `catalog-prune` guarda `channel_resolutions` só dos 3 runs mais recentes e dos
  runs apontados por `current.json`/catálogo (9,2 GB de 31 GB do `catalog.db`).
- VOD agendado aos domingos às 07:00 (`weekly-vod`); só rodava à mão.
- Daily e full deixam de gravar o inventário VOD no `catalog.db` do run linear
  (`IPTV_CATALOG_PERSIST_VOD=1` religa): eram 2,59 M de 5,97 M origens por run,
  ~37 min de persistência e nenhum leitor (o Cinema usa o `vod.db`).
- Preflight HTTP: o AIMD por host pode subir de 8 até
  `IPTV_HTTP_PREFLIGHT_MAX_PER_HOST` (padrão 24). Com teto igual ao piso, os
  hosts com milhares de URLs seguravam cada lote em ~280 s (12 req/s com 64
  conexões na full de 17/10).
- Build do Hub em Vite 8 com electron-vite 6 (renderer ~5x mais rápido para
  compilar) e rodada de patch/minor: hls.js 1.7.4, Electron 44.10.1,
  lucide-react 1.66, ruff 0.17, pytest 9.2 e mypy 2.4.1.

### Corrigido

- Live no Safari ficava em tela preta quando o ffmpeg esgotava os reinícios:
  o manifesto parado agora responde 502 e o player troca de fonte.
- Proxy de logos: a allowlist percorria os 35 mil canais sob o lock do
  catálogo em cada pedido (~260 ms), enfileirando a API inteira atrás dos
  logos (até 8,2 s por logo e 4,2 s num `/api/state`). Agora é um conjunto
  reconstruído na recarga do catálogo, e logos em cache não consultam DNS.
- Baseline de saúde: cada escopo de comparação exige 3 runs e há um último
  escopo por tipo + preset. Com egress do Mullvad e `config_hash` mudando a
  cada run, o catálogo ficava em "baseline em formação" enquanto a taxa caía de
  47% para 37% (17/10) sem alerta.
- Circuit-breaker do probe: timeout depois de preflight HTTP 2xx/3xx não conta
  mais como host fora do ar (abriu 221 circuitos em 17/10, contra 130 em 16/10).
- 2ª passagem tardia: breaker próprio por host (vale também na full) e
  prioridade para streams publicados no run anterior, que a histerese seguraria
  sem prova; a full de 17/10 reprovou com 21,2% do publicado dependente de
  histórico, e um host morto consumiu 2.876 retentativas.
- Bot: daily e full do cron passam a usar o checkpoint de `run-progress` fora da
  validação (merge/normalize não aparecem mais como "fetch 100%" parado), o
  status degradado mostra o motivo, e comando desconhecido é ecoado.
- Watchdog: "fonte voltou ao normal" vira contexto, não ponto de atenção.
- Relatório de fontes separa "confiabilidade caindo" de "uptime baixo".

## [1.13.0] - 2026-10-15

### Adicionado

- Ajustes do pipeline editáveis pela UI (`config/runtime_settings.json`),
  aplicados por cima do `.env` no início de cada run, sem recriar contêineres.
- Player Android no modelo do app do YouTube: controles que somem sozinhos,
  toque duplo para ±10 s, CC, engrenagem com fonte/áudio/denúncia, PiP e girar
  a tela; paisagem é a tela cheia e brilho/volume são sliders verticais no
  estilo Netflix.
- Sidebar Android com seções, ícones e contadores do Hub, mesmo logo do Hub no
  app e ícone adaptativo redesenhado a partir do logo.
- `tools/android_emulator.sh` (SDK, AVD API 37 com Google Play Services) e
  `LiveSoakTest` para medir canais ao vivo reais no aparelho.

### Alterado

- Uma única validação diária, à 00:00 (slot `daily-00`), que também faz a
  descoberta; o run das 14:00 foi removido.
- Desktop e web usam a mesma latência no `hls.js` e detectam travamento de live
  em 12 s, tentando outro caminho da mesma fonte antes de trocar de fonte.

### Corrigido

- Lives Xtream que caíam em 2–3 s (conta acima do limite de conexões): Hub,
  web e Android preferem o `.m3u8` da própria origem e voltam ao TS se falhar;
  o Android recarrega a playlist pela URL original, não pelo token expirado.
- Relays TS do Electron e do `/hls-proxy` entregam só pacotes inteiros, com
  sync em qualquer deslocamento; só o stream marcado `live=1` é religado, e o
  FFmpeg só usa `reconnect_at_eof` em `.ts`, sem reabrir VOD em loop.
- Reinícios do FFmpeg live com backoff e limite; HEVC sem decoder no navegador
  vai direto à normalização em H.264.
- Cast no Android não derruba mais o app em aparelhos com Google Play Services.
- Notch não cobre mais textos em paisagem; busca não se sobrepõe ao cabeçalho.
- Canais FAST com numeração no título voltam a agrupar com a emissora.
- Alertas de host e de queda sem falsos positivos de streams não testados ou
  hosts bloqueados de propósito.

## [1.12.0] - 2026-10-12

### Adicionado

- Android nativo conectado ao Control Room: Cinema e Operações, configuração
  segura de endpoint e credenciais, catálogo remoto, reprodução com
  MediaSession/PiP, retomada de VOD e suporte aos headers permitidos por item.
- Ingestão incremental separa as coortes linear e VOD, reutiliza resultados
  somente sob identidade auditável e volta ao processamento integral quando o
  cache está ausente, inválido ou incompatível.
- Validação intercala candidatos por host para reduzir espera concentrada sem
  aumentar probes, concorrência, timeouts ou perda de cobertura.
- Headers de reprodução por item (`User-Agent`, `Referer`, `Origin`, `Cookie`)
  atravessam parser M3U, catálogo VOD e canais ao vivo até o Electron, em
  probes, redirects, HLS, DASH, Range e fallbacks ffmpeg/mpv.
- Perfis de validação auditáveis: subfases, histórico limitado de tentativas e
  identidade opaca de entrada/coorte para comparar baselines.
- Poda pós-release (`prune-releases`, `tools/ci/prune_releases.py`): o projeto
  privado guarda só a release corrente e o espelho público as três últimas.
- Limpeza diária do host do runner (`tools/ci/host_ci_cleanup.sh`): caches
  órfãos, imagens sem tag antigas e tags `streamworks-local` excedentes.

### Alterado

- Hub adota Bun 1.4.3 para instalação e auditoria, com `bun.lock` único.
  Builds, testes e scripts continuam em Node; o launcher usa instalação
  congelada e recompila quando o lockfile muda.
- Runtime portátil atualiza aiohttp para 3.14.5.
- Cache Android do CI com chave única `android-v4`, gravada só pelo branch
  padrão: tags e MRs passam a compilar com cache quente e o host deixa de
  acumular 1–2,5 GB por ref.
- Retenção do GitLab: `keep_latest_artifact` desligado e pipelines apagados
  automaticamente após 30 dias nos dois projetos.
- Dependências: Electron 44.5.1, lucide-react 1.52, Vitest 5.0.3,
  typescript-eslint 8.71.1, mypy 2.4.0, Ruff 0.16.10 e imagens do CI.
- `sweet-full`, CLI e runners usam 56 workers como padrão; lotes de preflight
  têm deadline de 10 minutos e itens pendentes seguem para a fase ativa.
- EPGs com falha repetida entram em backoff diário exponencial, mas continuam
  sendo retestados integralmente pela validação full.

### Corrigido

- Gate Python inclui o checkout no caminho de importação dos testes e o smoke
  Android aceita qualquer contagem positiva da suíte instrumentada, sem falhar
  quando novos testes são adicionados.
- Progresso do run preserva a identidade do run/attempt enfileirado; heartbeat
  e reset não simulam avanço.
- Runner preserva recuperação terminal e pointers novos após crash entre
  escritas.
- `hub-e2e` instala `ffmpeg`, exigido pelo E2E de headers, e o teste de headers
  fecha a conexão SQLite que reprovava `pytest-versions` (3.14) no main.
- Baseline de desempenho reaproveita runs compatíveis quando só slot ou imagem
  mudam, sem misturar tipos de run, configuração ou egress.
- Verificação diária/cutover do catálogo usa `quick_check`; a auditoria profunda
  virou `catalog-verify --deep`, com progresso periódico.
- Discovery descarta placeholders codificados e o seed redundante do repositório
  `jromero88/iptv`, cujo README listava dezenas de arquivos removidos.
- Circuit breaker diário volta a ficar ativo e publica trips, probes evitadas,
  canários half-open e recuperações por run.
- Parser `EXTINF` respeita vírgulas dentro de atributos e reverte aspas/barras
  escapadas, evitando títulos corrompidos e divergência no cutover do catálogo.

## [1.11.0] - 2026-09-30

### Adicionado

- **Curadoria de país por canal** (`config/channel_countries.txt`, formato
  `país|slug`): vence todos os sinais automáticos no pipeline, no catálogo e no
  Control Room, para listas brasileiras que republicam canal de fora sob o
  prefixo `br-`. Os slugs vêm de `src/iptv_slug.py`, o mesmo vocabulário da
  curadoria de logo.
- País do canal também sai do grupo que é só a sigla (`"US"`) e do último token
  do `tvg-id` (`...-sports-us`), antes do prefixo da fonte.

### Corrigido

- Lista de canais com `#EXT-X-SESSION-DATA` deixou de ser tratada como stream
  HLS direto: só `#EXT-X-TARGETDURATION` ou `#EXT-X-STREAM-INF` marcam manifesto.
- Alias de logo curado com `uk` casa com canal gravado como `gb`, e vice-versa.
- Run daily/full interrompido por parada dos containers não fica mais
  `running` para sempre: o `scheduler` fecha órfãos como `interrupted` ao
  subir (`run_state.py reconcile`), só quando o lock do pipeline está livre.
- Telegram: fechar um run antigo (reconcile ou `run_state finish` manual) não
  silencia mais o heartbeat de uma full em curso. O bot tomava o ponteiro com
  `updated_at` mais novo como o run atual; agora qualquer ponteiro `running`
  mantém o heartbeat.

### Alterado

- **Control Room: dashboard reorganizado por seções** (Controle, Fontes,
  Performance e Histórico): reduz o scroll e mantém player, catálogo e
  diagnóstico agrupados, preservando DOM, payload e fallbacks de reprodução.
- Watchdog: orçamento do `catalog.db` sobe de 6 GiB para 12 GiB
  (`IPTV_CATALOG_WARN_BYTES`). Os ~9 GB atuais são a janela útil de 10 runs,
  sem página livre para recuperar com VACUUM.
- Auto-block diário (`host_block_remote.sh`) passa a usar
  `hosts-block --collapse --with-dead`: hosts com 0 ok nos últimos 3 runs
  entram com o mesmo TTL de 14 dias. Painel morto nunca "colapsa" e ficava fora.
- Fontes: 23 listas novas (`disc26-*`) achadas por busca reversa dos hosts
  produtivos da full `a4d99766` em repositórios com push em 2026; 12 hosts
  mortos (~28 mil URLs, 404/403/sem resposta direto e via VPN) bloqueados até
  2026-10-14.
- Contexto de conexão repete a consulta a `am.i.mullvad.net` até 3 vezes: uma
  resposta não-JSON logo após recriar os containers fazia a full rodar com 32
  workers em vez dos 56 do túnel.
- Esportes do Brasil: BandSports, X Sports e SportyNet ganham nome e logo
  padronizados como ESPN/SporTV; "XSport" junta ao X Sports. "SportTV 1/2"
  (dois T) é o Sport TV português, Eurosport vira edição europeia (EU) e o
  Red Bull TV dessas listas vai para o card britânico. Globo SP e Record SP
  (versaletes normalizados, logo da rede) passam a Notícias; TV Paraná Turismo,
  TVE Bahia e Universal Premiere saem da prateleira de esportes.
- Revisão da prateleira de esportes do Brasil (173 → 167 cards): 32 famílias
  de campeonatos, feeds de streaming e ligas ganham nome e logo únicos
  (Paulistão Play/YouTube, Copinha, Bundesliga, Paranaense, Copa do Nordeste,
  Copa do Brasil, LNF Futsal, Superliga de Vôlei, Canal GOAT, Furacão, NBA
  League Pass, UFC Fight Pass, Disney+ Futebol/Tênis, MLS Season Pass, NFL/NHL
  Network, entre outras). A logo da CazéTV, que uma fonte pendura em todo feed
  de evento, sai de ~70 cards de outros canais. Sinais extras do SporTV viram
  SporTV 5–9, "NBA Pass" junta ao League Pass e jogos avulsos da MLS viram o
  feed numerado do Season Pass. Nova modalidade "Vôlei" e competições
  brasileiras entram na faceta Futebol.
- Logos oficiais: Paulistão (também no Paulistão Play/YouTube), Copinha 2026,
  Catarinense 2026, OneFootball (ícone do app), NSports (padrão único),
  PFL MMA, SportOutdoor.tv, TNA Wrestling, Hard Knocks Fighting e
  FloGrappling. SportOutdoor.tv (IT), TNA e FloGrappling (US) e Hard Knocks
  Fighting (CA, os streams são da promoção de MMA, não da série) saem do card
  brasileiro. O proxy de logos aceita PNG com metadado depois do IEND, que
  derrubava a logo do Paulistão como "upstream incompleta".

### Dependências

- Hub: `@types/node` 26.6.3, `typescript-eslint` 8.71.0, `vitest` e
  `@vitest/coverage-v8` 5.0.2. Python dev: `coverage` 7.16.2, `pytest-mock` 3.16.0.
- Renovate: `@vitejs/plugin-react` travado em `<6` (exige vite 8, que o
  electron-vite 5 não aceita) e `multidict` em `<7` (aiohttp 3.14.3 exige `<7.0`).

## [1.10.0] - 2026-09-25

### Adicionado

- **Lane de início lento na validação**: hosts válidos cujo primeiro frame passa
  do timeout do 1º passe (FAST com SSAI) vão direto ao passe tardio de 24 s, em
  vez de gastar o 1º passe de 10 s só para serem adiados. No full de 2026-09-25,
  96% dos 4.707 recuperados na 2ª passagem eram desse tipo. Knobs
  `IPTV_SLOW_START_LANE`, `IPTV_SLOW_START_MIN_VALID` e
  `IPTV_SLOW_START_MIN_AVG_SECONDS`.
- Telegram: `/trigger` e `/full` sem preset respondem com botões de preset
  (padrão marcado com ⭐); `/status` ganhou atalhos; novo `/agenda` lista as
  próximas execuções lidas do cron do contêiner.

- **Cofre de streams** (`src/iptv_vault.py`, `data/stream_vault.db`): cada
  stream fica em ouro, suspeito ou rejeito.
  - Vira rejeito após 3 falhas definitivas seguidas (404, TLS, DNS, conteúdo) ou
    6 brandas (timeout, 401, 403, geo). Fica fora da validação com reteste em 7,
    14, 28 e 56 dias; 3 dias para falhas brandas.
  - Stream com ok nos últimos 30 dias nunca descansa.
  - O pulo aparece como `not_tested: vault_rejected`, aceito pelos gates do full.
  - No primeiro daily, 20.759 streams descansaram e a validação caiu de 2h25
    para 29 min.
- **Jazida própria** (`data/vault/vault.m3u`): `apply_quarantine` copia os
  streams funcionais da fonte antes de comentá-la, e o merge injeta o arquivo
  como a fonte `streamworks-vault`.
  - URLs tokenizadas ficam de fora.
  - A reativação de uma fonte remove as cópias dela.
- `streamworks vault [stats|retest|seed|unretire]` com `--host`, `--source`,
  `--all`, `--runs` e `--force`.
  - `seed` reconstrói o cofre a partir do `catalog.db`.
  - `unretire` desfaz uma aposentadoria.
- Telegram: `/vault` e `/vault retest <host>|all`.
- Hub: card "Cofre" na aba Estatísticas.
- `stats.json`: `vault_resting` e `vault_rescued`.
- `ranking.csv`: coluna `vault_skipped`.
- Backup semanal inclui `stream_vault.db` e `data/vault/`.
- PWA no iPhone/iPad:
  - safe-area do notch com variáveis `--safe-*` e utilitários `pt/pb/pr/px-safe`
    na topbar, na raiz do app, nos drawers do Cinema, na busca e no player;
  - filmes e episódios no navegador tocam por `/stream-transcode?vod=1`: HLS EVENT
    completo lido da origem por uma conexão só, sessão de 30 min
    (`IPTV_TRANSCODE_VOD_TTL`) e um VOD ativo por vez.

### Alterado

- Telegram atualizado para o backend Docker local: sem menções ao droplet,
  `/help` e menu de comandos reescritos, `/presets` descreve cada preset,
  `/disk` mede o volume de dados, horário duplicado só quando os fusos diferem.
- Progresso do run no Telegram mostra a porcentagem do probe ativo (o total do
  pool conta cofre e preflight como feitos), reconhece a etapa de logos e só
  mostra o ETA máximo da 2ª passagem nos primeiros 10%.
- O watchdog resume transições de fontes acima de 8 linhas; a troca em massa de
  `sources.txt` de 2026-09-24 gerou um alerta de 71 itens.
- Com VPN ativa, o runner full usa na 2ª passagem os mesmos workers do 1º passe.

- `sweet-full` é o preset do daily agendado, do `/trigger` e do full. O daily
  usa o perfil de validação do full: sem reúso de negativos, sem circuit breaker
  e com segunda passagem de 24 s. Em 2026-09-23, publicou 18.208 streams contra
  10.884 do `sweet-daily`.
- A source-health semanal aposenta fontes abaixo de 10%, inclusive as de alto
  volume, com resgate ao cofre. Mantém ativas as fontes com streams tokenizados
  válidos.
- A nota da fonte (`suggest_quarantine`, `source_reliability`) conta streams em
  descanso como falha.
- O orçamento de logos do i.imgur.com começa pelas URLs nunca checadas ou mais
  antigas.

### Corrigido

- Hub desktop: o service worker da PWA, registrado também no Electron e
  persistido no perfil, interceptava a navegação do start seguinte para `/app/`,
  que nunca concluía (janela vazia). O processo principal limpa service workers
  e caches antes de carregar a página, e o renderer não registra mais o worker
  dentro do Electron. O `hub-e2e` falhava em ~50% dos segundos starts.
- Cada probe de stream abria um `pipeline_run` no `catalog.db`: o commit
  `173ebe0` deslocou o `@pipeline_stage` de `validate_playlist` para
  `_validate_stream_timed_compat`, que roda em threads sem o contexto do run.
  Eram ~31 mil escritas por full, avisos `database is locked` e o run marcado
  `completed` no meio da validação.
- O `OSError` órfão de resolução DNS que o aiohttp joga no loop deixou de virar
  um traceback de ~18 linhas por host no log do run.

- `suggest_blocked_hosts`, `suggest_collapsed_hosts`, `source_reliability` e
  `catalog_stability_stats` ignoram runs sem validação. Runs de VOD zeravam as
  sugestões e a estabilidade.
- Um ETag com surrogate UTF-8 abortava a gravação de todas as observações de
  logo do run.
- Uma URL adiada pelo orçamento do imgur apagava a última logo acessível.
- Nenhum filme ou episódio tocava no Safari (403 "url fora do catalogo
  local"): a allowlist do proxy web agora consulta o catálogo VOD publicado
  (`VodCatalog.has_url`, índice `idx_items_url`). O 403 traz
  `errorCode: "not_in_catalog"`, com mensagem própria no player.
- O `/hls-proxy` corrige o `Content-Range` incoerente dos painéis Xtream, que
  fazia o AVFoundation abortar o vídeo progressivo.

## [1.9.0] - 2026-09-22

### Adicionado

- **Capas HD e ficha técnica no Cinema** via TMDB (`TMDB_API_TOKEN`), com OMDb
  opcional (`OMDB_API_KEY`) para IMDb, Rotten Tomatoes e Metacritic. O cache
  SQLite fica em `data/cache/vod_metadata.db`, fora do snapshot VOD. Miss expira
  em 30 dias e found em 180 dias.
- `streamworks vod-enrich [--budget N] [--kind movie|series|all] [--workers N]
  [--refresh]`. O mesmo enriquecimento roda, com budget, depois da publicação do
  VOD.
- Hub:
  - pôster `w342/w500/w780` com `srcset` e fallback para o logo e depois para a
    inicial;
  - badge de nota e chip LEG/DUB/DUAL;
  - backdrop no hero;
  - `TitleDrawer` para filmes;
  - `SeriesDrawer` com a ficha da série;
  - atribuição ao TMDB.
- Telegram:
  - `/enrich [n|all] [movie|series]` enfileira o `vod-enrich` na fila durável;
    o `pipeline-runner` executa o job como os demais;
  - `/vodstatus` mostra a cobertura das fichas TMDB, as notas IMDb pendentes e
    o estado do último enrich;
  - o progresso automático acompanha o enrich;
  - o fim do enrich (sucesso, falha ou cota OMDb esgotada) chega uma vez pela
    outbox.
  - O estado fica em `data/run-state/latest-vod-enrich.json`.
- Operações do Hub reorganizadas:
  - aba **Visão geral** (padrão), servida por `GET /api/operations/overview`.
    Mostra VPN, IP de saída, DNS e proxy do último run. Lista os jobs do
    `deploy/docker/streamworks.cron` com a próxima execução e a última
    atividade, e destaca os jobs conhecidos que não estão agendados (VOD,
    `vod-enrich`). Mostra as integrações do `.env` (só se estão configuradas,
    nunca os valores), os últimos runs e a fila;
  - **Estatísticas** saiu da barra lateral e virou aba de Operações. O slug
    antigo `#/operations/stats` abre direto nela;
  - a aba **Validar** passou a ter um card por preset, com descrição, workers,
    timeout, mediana de tempo e de válidos medida em
    `data/performance_history.json`. Presets sem runs mostram uma estimativa
    extrapolada, marcada com `≈`. `/api/presets` ganhou `description`,
    `benchmark`, `estimate_seconds` e `estimate_basis`.

### Corrigido

- O matcher do TMDB perdia títulos conhecidos. Agora, quando a busca estrita
  falha, ele tenta:
  - o ano dentro da busca ("Mulher-Maravilha 1984");
  - uma janela de ±3 anos ("Marighella (2019)" é 2021 no TMDB);
  - os títulos alternativos dos candidatos ("Orações para Bobby").

  Ele também tira rótulos de catálogo (`S01`, `T5`, `Série`, `Dorama`) e aceita
  título que é só o ano ("1917"). A cobertura de capa foi de 94,7% para 96,0%
  nos filmes e de 93,5% para 95,9% nas séries.
- `vod-enrich` vazava um descritor por consulta ao cache, porque
  `with sqlite3.connect()` não fecha a conexão. O enrich completo morria com
  `unable to open database file` depois de cerca de 1.000 chaves (ulimit 1024
  do container).
- `print_json` injetava códigos ANSI no JSON quando a saída ia para pipe ou
  arquivo, porque o rich obedece `FORCE_COLOR` mesmo sem TTY. Fora de
  terminal, o JSON sai cru.

### Documentação

- `docs/reference/commands.md` documenta `vod-enrich`, e
  `docs/reference/configuration.md` documenta `TMDB_API_TOKEN` e
  `OMDB_API_KEY`.
- `docs/platforms/hub.md` descreve as novas abas de Operações e a ficha TMDB
  no Cinema.

## [1.8.0] - 2026-09-18

### Resultado do degrau 48 workers + estreia da slow lane (run `eb3dd92a…`, 2026-09-18)

- **2h12m, 16.308 publicados (recorde da série), transitórios 13,39%**
  (melhor marca: 20,2% → 14,44% → 13,52% → 13,39%), `valid_drop_pct = −2,92%`
  (taxa de sucesso subiu). Gate `ok:true`, cutover atômico; o daily das 02:00
  herdou o cache fresco e republicou 16.263 em 40min.
- Slow lane estreou: 14 hosts / 127 URLs adiadas, 9 recuperadas (7,1% —
  moribundos confirmados), custo de cauda ~95s no fim do run.
- Critérios de aceite: 4/5 (uniformidade de lotes falhou — dispersão 129% por
  variância do túnel de madrugada — mas o dano que ela antecipa não se
  materializou). Veredito e regra de rollback em
  `docs/operations/performance-roadmap.md`.

### Adicionado (slow lane e degrau 48w)

- **Slow lane** (`IPTV_SLOW_LANE=1`, default): hosts cronicamente lentos
  (custo ≥15s por falha, sucesso <15%, amostra ≥5 falhas, em todas as últimas
  3 fulls — via `host_probe_ranking` dos `validation.json`) saem da fila
  principal e são re-testados ao final do run com timeout longo e 32 workers.
  Elimina ~31min de parede por run pagos a hosts moribundos sem perder
  cobertura (placeholders sobrescritos no final; métricas em
  `validation.json.slow_lane`). Testes em `tests/test_slow_lane.py`.
- **Degrau 48w aplicado**: `IPTV_PRESET_WORKERS_VPN=48` em
  `deploy/docker/.env` — critérios de aceite e rollback (remover a env) em
  `docs/operations/performance-roadmap.md`.
- **ETA da 2ª passagem no Telegram**: o bot reconhece as linhas da 2ª passagem
  (`segunda passagem X/Y (%) recuperados=Z`) como etapa de progresso e extrai
  `eta_max_s` da linha de início — fim da leitura de "travado".
- **Contexto de conexão em containers sem `ip`**: fallback para
  `/proc/net/route` quando o binário não existe (container via `network:host`).
- Corrida de melhorias 32w validada em produção (`6bec9e39…`): 2h18m,
  15.809 publicados, transitórios 13,52%, `valid_drop_pct` 0,02% — dobro da
  concorrência, qualidade idêntica. Detalhes no
  `docs/operations/performance-roadmap.md`.

### Resultado do degrau 32 workers (run `6bec9e39…`, 2026-09-17)

- **2h18m, 15.809 publicados, transitórios 13,52% (gate `ok:true`),
  `valid_drop_pct = 0,02%`** — dobro da concorrência com qualidade idêntica
  (success rate 41,77% vs 41,78%). Válidos no ar: functional.m3u promovido.
  `validate` caiu de 14.116s para 7.856s (−44%); 2ª passagem ~43min (de 1h33m);
  recuperação 3.495/10.961 (31,9%). `ffmpeg_peak=32`, RSS pico 732 MB,
  `eagain=0` — sem sinal de saturação.
- `performance_history.json` agora registra os dois runs com `connection`
  embutido (benchmark por egress operando de ponta a ponta).
- Roadmap de performance e critérios do próximo degrau (48w) em
  `docs/operations/performance-roadmap.md`.

### Alterado (concorrência e telemetria da full-validation)

- Resultado do A/B Mullvad (`26683f1d…`, 2026-09-17): **PASSOU e publicou** —
  15.963 funcionais, transitórios não resolvidos **14,44%** (< teto 15%), gate
  `ok:true`, em **4h04m** (vs 4h36m do run VPN-off que reprovou com 20,2%).
  Preflight −48% (64min→33min), −4.176 probes na fase ativa, lote 1 2,6× mais
  rápido. Recuperação da 2ª passagem: 3.724/11.699 (31,8%).
- Novo `IPTV_PRESET_WORKERS` (override de workers do preset sem criar preset
  novo). O runner da full ativa `IPTV_PRESET_WORKERS=32` automaticamente quando
  o contexto de conexão detecta VPN ativa (`IPTV_PRESET_WORKERS_VPN` ajusta);
  sem VPN, calibração de 2026-09-03/05 segue valendo.
- 2ª passagem tardia: concorrência sobe de `min(workers,16)` para
  `min(workers*2, IPTV_ACTIVE_DEFERRED_RETRY_WORKERS|32)` — rede já sustenta 64
  conns de preflight; pior caso do run anterior era ~4h53m de bloco silencioso.
- Telemetria da 2ª passagem: linha de início agora traz workers e `eta_max_s`,
  e progresso é logado a cada 250 conclusões (`X/Y (%) recuperados=Z`) — o bot
  volta a enxergar progresso durante a etapa que antes era 100% silenciosa.

### Adicionado (contexto de conexão por run)

- `tools/ci/connection_context.py`: snapshot de conexão no início de cada run
  (VPN/egress/rede/DNS/proxy). Fonte primária `am.i.mullvad.net/json` +
  `mullvad status` + rota default + resolv.conf + probe do unbound; best-effort
  (nunca falha o run). Schema `streamworks-connection-context/v1`.
- Runner full e daily coletam o contexto pós-lock e o gravam no run-state
  (`run_state context --context-file`) e no corpo da notificação Telegram de
  início (`VPN: … · Egress: … · Rede: … · DNS: …`). Daily embute via
  `run_state start --context-file`.
- Contexto refletido no benchmark (`performance_history.runs[].connection`,
  `_load_run_connection`) e na API/HUB (`GET /api/run-history` →
  `entry.connection`; painel "Playlists e histórico" exibe VPN, egress,
  provedor, interface, DNS, unbound, proxy e horário de coleta).
- Experimento Mullvad (2026-09-17): relay `br-sao-wg-202` (São Paulo,
  DataPacket, egress `169.150.198.82`), auto-select = menor ping desde BH.
  Full `26683f1d…` (preset `sweet-daily`, A/B do run `65835ed0` VPN-off)
  disparada pela fila durável. Lote 1 de preflight: 262s vs 685,6s VPN-off.
- GEO `Zaman-Topu/Ip-tv-Collection` esclarecido: o `FINAL_IPTV_GEO.m3u` é
  multi-país (India ~93: Zee5 `z5amshls.akamaized.net` + botallen.live;
  Bangladesh ~83: digijadoo; UK ~50: BBC `uk-live.akamaized.net`; Vietnam 45:
  fptplay; além IT/FR/AR/DE/SO) — não existe "um" GEO correto. Mullvad não tem
  exit na Índia/Bangladesh/Vietnã; tem UK/IT/FR/AR/DE/TR.

### Alterado (full-validation)

- Diagnóstico do run `65835ed0…` (2026-09-16/17, 20,2% transitórios não
  resolvidos): 11.241 candidatos na 1ª passagem, orçamento de retry de 10.000
  e piso de 18s deixaram 8.005 sem veredito. Recuperação de 33,8% na 2ª
  passagem indica cauda sensível a timeout, não classificador falso. Ranking
  por host (`host_probe_ranking`) mostra falhas lentas (≥6s/falha,
  provável timeout) dispersas em 1.791 hosts distintos — cauda longa, sem
  culpado único — consumindo 74% do tempo perdido do run.
- Novo `IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT` (padrão 0 = comportamento
  anterior): piso de timeout aplicado somente à 2ª passagem tardia
  (`max(timeout, piso)`), sem afetar a 1ª passagem nem o preset.
- `run_full_validation_remote.sh`: teto de retry sobe de 10.000 para 15.000
  (`STREAMWORKS_FULL_DEFERRED_RETRY_LIMIT`) e exporta
  `IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT=24` — só full-validation; o daily
  (`sweet-daily` 18s) preserva a calibração de cauda de 2026-09-03/05.
  Docker local rebuilt e recriado (`deploy/docker/.env` fixa o teto em 15000).
- `IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS` permanece 0 na full, por design: os
  4 lotes assíncronos do run variaram 190s–888s (4,7×) sob carga idêntica,
  sugerindo degradação de egress na janela — uma única noite ruim não pode
  bloquear ~1.791 hosts por 14 dias. Quarentena segue manual (auditoria de
  `transient_host_suggestions` + `blocked_hosts.txt`).
- Hub Electron: aba "Playlists e histórico" em Operações. `GET /api/run-history`
  junta fila (`pipeline-queue/history`), run-state, `quality-<run_id>.json` e a
  linha final do log; `POST /api/run-history/activate` publica um snapshot
  anterior verificado (`snapshot_rollback`, SHA-256 por artefato), sem
  revalidar. Runs reprovados pelo quality gate permanecem bloqueados. Painel
  segue a identidade visual existente (cards, pills,
  tabular-nums).

## [1.7.6] - 2026-09-15

### Adicionado (consistência operacional)

- Estado estruturado por execução em `tools/ci/run_state.py`
  (`data/run-state/run-<id>.json` + ponteiros `latest-daily/full`). Daily e
  full-validation registram início e estado terminal (`completed`, `failed`,
  `skipped`, `interrupted`), e `publish_status.py`/watchdog passam a ler esse
  estado em vez de inferir por `mtime` de log — um log incompleto não pode mais
  substituir uma full bem-sucedida e produzir `last_full_validation=unknown`.
- Contrato canônico de métricas da validação (`metrics_contract`), com gate que
  bloqueia o relatório quando `pool = testados + não testados`,
  `testados = frescos + cache`, `válidos = frescos válidos + cache válido` ou
  `publicados = válidos + histerése` não fecham. `validate_full_run.py` recusa
  publicação sem o contrato.
- Coortes de desempenho: `run_kind`, `preset`, `slot`, `config_hash`,
  `image_digest`, `egress_id` e `cohort_key` persistidos em
  `performance_history` (schema v2); baselines comparam daily com daily e full
  com full. Sem execução comparável, deltas permanecem nulos e Telegram/Hub
  mostram “baseline em aquecimento”, em vez de inventar diferença contra zero.
- Ranking de custo/contribuição por host (`host_probe_ranking`) e bloco
  `probe_optimization` com probes evitados, canários half-open e recuperações.
- Idempotência do Telegram por `run_id + event_type`
  (`STREAMWORKS_TELEGRAM_EVENT_KEY`), com reserva sob lock e ledger de entregas;
  chamadas repetidas depois de uma entrega confirmada não duplicam a mensagem.
  Como a Bot API não oferece chave idempotente, timeout após aceite remoto ainda
  é uma ambiguidade inevitável e pode resultar em reenvio.

### Corrigido (consistência operacional)

- `watchdog.sh` carrega `.env` antes de resolver fuso e data; todo o stack
  (cron Docker, cron instalado, runners, bot, backup) usa `America/Sao_Paulo`.
  O falso "pipeline não rodou" próximo das 21h BRT desaparece.
- Alertas do watchdog classificados em `critical`, `warning`, `recovery` e
  `info`; a contagem enviada conta apenas itens acionáveis, e pipeline em
  execução ou skip por lock viram contexto, não alerta.
- Heartbeat do bot encerra ao observar estado terminal da fila ou do run-state,
  em vez de seguir lendo log antigo. Mensagens de progresso e conclusão exibem
  o `run_id`, permitindo correlação inequívoca com fila, estado e relatório.
- `publish_status.py` prioriza estado diário estruturado e, no fallback da full,
  ignora logs mais novos sem marcador terminal; cooldown ou processo interrompido
  não substituem a última full concluída por `unknown`.

### Validado (Docker local, 2026-09-14)

- Run real pela fila durável (`6e18f15424db46c5bcb5f831d0654603`,
  `daily/sweet-daily`, origem Telegram) concluiu com exit `0` em `2h23m`; fila e
  run-state terminaram em `completed`, com notificação inicial e final aceitas.
- Contrato `streamworks-validation-metrics/v1` válido: pool 39.830 = 38.113
  testados + 1.717 não testados; testados = 18.439 frescos + 19.674 cache;
  válidos/publicados 9.532 = 6.170 frescos + 3.362 cache, sem histerese.
  Taxa fresca 33,46%, taxa incluindo cache 25,01%, score 100 e baseline da nova
  coorte em aquecimento. A validação consumiu cerca de 95% dos `2h23m`.
- Full real fail-closed em 15/09 (`6143a26af6bc49c88255db86ee8d59ed`):
  39.515 streams frescos, zero cache hit e 243 DRM explicitamente não suportados.
  O contrato fechou, mas 7.151 transitórios (17,99%) excederam o teto de 15%; o
  cutover foi bloqueado, mantendo o snapshot e o cache ativos anteriores.

### Adicionado (pipeline)

- Preset de validação compatível `balanced` (12 workers, timeout 20 s), calibrado
  empiricamente em 2026-09-04 para o link residencial com VPN desligada, em
  duas rodadas de medição com o preflight real (HTTP + probes ffmpeg):
  48 conns + 24 ffmpeg ainda inflava o DNS p95 para 6 s; a configuração final
  de 24 conns + 12 ffmpeg estabilizou em RTT p95 76 ms e DNS p95 262 ms
  (≈ baseline idle), com 41 erros de DNS em 5 min (ruído de hosts mortos).
  `run_full_validation_remote.sh` usa 24 conexões e batch 2000 quando
  `preset=balanced`. O default atual da full é `sweet-full` (32 workers/14 s);
  `balanced` fica disponível para diagnóstico conservador sem derrubar a conexão.

### Adicionado (Docker local)

- Serviço `unbound` no `compose.yml` (imagem `madnuttah/unbound:1.26.0-1`, fixada
  na versão upstream NLnet Labs) como cache DNS exclusivo dos containers, com IP
  fixo `172.28.0.53` em subnet própria `172.28.0.0/16`. Configuração em
  `deploy/docker/unbound.conf`: caches de 128m/256m/64m, negative-cache de 64m
  (`cache-max-negative-ttl: 3600`), `serve-expired`, `prefetch`, DNSSEC ligado e
  cópia local da zona raiz (RFC 7706). Sem porta publicada e com `access-control`
  restrito à rede do compose.
- Dependências `aiodns==4.0.4` e `pycares==5.0.1` via
  `deploy/docker/requirements-docker.txt`, instaladas apenas na imagem Docker —
  `requirements-runtime.txt` (Python portátil dos pacotes desktop) permanece
  intocado.
- `IPTV_DNS_NAMESERVERS` em `deploy/docker/.env` (e `.env.example`): valor `auto`
  liga o resolvedor assíncrono do aiohttp lendo o `resolv.conf` do container;
  vazio preserva o comportamento padrão fora do Docker.

### Alterado (Docker local)

- `Dockerfile`: instala `requirements-docker.txt` além de
  `requirements-runtime.txt`.
- `compose.yml`: bloco `build.network: host` na âncora `x-streamworks` e `dns:
  172.28.0.53` nos serviços que herdam a âncora (o `gateway` e o
  `gitlab-runner` não herdam e seguem pelo DNS padrão do Docker).
- `src/iptv_http.py`: nova `build_dns_resolver()` (fail-soft, devolve `None` sem
  `aiodns`), usada nos `TCPConnector` do `AsyncHttpClient`; `src/iptv_logo.py`:
  `PublicLogoResolver` delega ao mesmo resolvedor quando disponível — a barreira
  fail-closed anti-SSRF foi preservada.

### Corrigido (Docker local)

- Saturação do DNS do host em 2026-09-04: com `IPTV_WORKERS=32` e preflight de
  catálogos com dezenas de milhares de hosts distintos, o caminho
  `aiohttp → 127.0.0.11 → 127.0.0.53` afogou o `systemd-resolved` (stub) e a
  máquina inteira ficou sem resolver nomes. Agora os containers resolvem via
  Unbound (cache) com upstream no DNS do Mullvad; verificado em carga:
  2100 consultas, 0 transações novas no `systemd-resolved` do host e 40 mil qps
  em cache quente.
- `docker compose build` falhava com Mullvad ativo: o `resolv.conf` dos passos
  `RUN` de build chega a ter 5 nameservers, o glibc lê só os 3 primeiros e o
  firewall do Mullvad bloqueia UDP/53 a partir das bridges do Docker — o `pip`
  morria em `Temporary failure in name resolution`. Corrigido com
  `build.network: host`, que monta o `resolv.conf` do host (`127.0.0.53`) nos
  passos de build.

## [1.7.5] - 2026-09-03

### Adicionado (pipeline)

- Revalidação de cache por amostragem determinística (padrão 5% via
  `IPTV_CACHE_REVALIDATE_SAMPLE_PCT`): os hits sorteados pelo hash SHA256 da
  URL — sem viés de ordem da playlist — são retestados no run, com prioridade
  para `.m3u8` e query sensível (`token`, `auth`, `sig`, `expires`).
- Adaptação por host: quando a confirmação da amostra cai abaixo de 50%
  (mínimo 5 URLs), o TTL válido encurta para 1 h nos hosts degradados.
- Métricas separadas de fresco vs. cache (`fresh_tested`, `cache_served`,
  estatísticas da amostra, hosts degradados, qualidade por fonte); o ranking
  agora ordena por testes frescos e as janelas de 7/30 d ignoram histórico
  de cache/legado.
- Data de execução congelada na entrada do pipeline: fetch, merge, validate
  e stats usam a mesma data mesmo que o run cruze a meia-noite.

### Alterado (Docker local)

- Setup Docker local publicável: `Dockerfile` + `compose.yml`
  (control-room, scheduler com cron, tor, gateway Caddy, runner),
  `tools/docker/setup_local.sh` e guia em `docs/operations/docker-local.md`.
- CI/CD acompanha: novas envs, watchdog com diretório, `publish_status` com
  métricas fresco/cache no Telegram/Hub, parse dos novos campos de
  validação, e mensagem de stop do droplet corrigida (disco parado continua
  faturando; só o destroy encerra a cobrança).

### Segurança (Docker local)

- A imagem roda como `streamworks` por padrão (`USER` no Dockerfile,
  Trivy DS-0002). `scheduler` (daemon cron do sistema) e `tor` (`chown` do
  datadir no arranque) fixam `user: root` no compose; control-room e
  telegram-bot já rodavam com o UID/GID do host.

### Corrigido (testes)

- O teste de rollback não-batelado do cache desativa a revalidação por
  amostragem: a URL do teste cai deterministicamente na amostra e seria
  retestada, explodindo o mock que proíbe teste — o mesmo padrão
  `patch.object(..., 0.0)` já usado pelos testes novos da revalidação.

### Alterado (tipos Node)

- `@types/node` 26.2 → 26.3. Typecheck, ESLint e os 237 testes do Hub
  continuam limpos.

### Alterado (Tailwind CSS 4)

- Tailwind 3 → 4. O plugin PostCSS passou de `tailwindcss` para
  `@tailwindcss/postcss`; `autoprefixer` saiu porque o v4 já cobre os
  prefixos modernos. O config TypeScript legado é carregado
  explicitamente por `@config` — v4 continua suportando-o, mas não o
  detecta mais automaticamente.
- `quality-badge` virou `@utility` de nível superior: no v4, uma classe
  CSS comum não pode ser alvo de `@apply`. Sem isso as quatro variantes de
  qualidade não compilavam. O preflight do v4 também reduzia a altura dos
  atalhos `<kbd>` no sidebar (26 → 20,28 px); `leading-5` preserva a
  geometria original.
- Comparação visual automatizada em Electron, no mesmo backend mock e
  viewport 1440×1000: DOM e classes idênticos, **zero** elementos com
  diferença de geometria após o ajuste. Build, typecheck, ESLint, 237
  testes com cobertura e E2E passaram.

### Alterado (dash.js 5)

- `dashjs` 4 → 5. A importação dinâmica passou para o bundle ESM moderno
  automaticamente pelo `exports` do pacote, e o asset de produção caiu de
  1.232 KB para 1.163 KB. A migração necessária foi aplicada:
  `streaming.buffer.stableBufferTime` → `bufferTimeDefault`; manter o nome
  antigo não dá erro no v5, mas o ignora e perde silenciosamente o buffer
  de 20 s planejado para o relay local. O teste do player agora verifica o
  contrato de configuração explicitamente.

### Corrigido (testes do Hub)

- A busca do `SearchOverlay` tinha flake de CI: esperava o debounce de 280 ms
  com o timeout implícito de 1 s do Testing Library, que ficava curto quando
  os 35 arquivos disputavam CPU. O teste passou a aguardar o resultado
  acessível por até 3 s (sem fake timers, para não mudar o agendamento da
  Promise). Três execuções consecutivas da suíte completa passaram.
- Endurecida a race residual do mesmo teste: sob contenção, o `findBy`
  resolvia antes de o `useEffect` reinscrever o listener de teclado com os
  `results` atuais — o `ArrowDown` caía num closure de lista vazia e o
  `Enter` tocava o item errado. O teste agora descarrega os efeitos e foca
  o input antes de simular as teclas.

### Alterado (Electron 43)

- `electron` 42 → 43. Os toolkits (`@electron-toolkit/preload`,
  `@electron-toolkit/utils`, `electron-vite` e `electron-builder`) já
  suportam a faixa, e o Node do CI (22.23.2) supera o mínimo 22.12 do
  Electron 43. Typecheck, ESLint, os 237 testes, build e E2E passam; o E2E
  inicia o Electron real duas vezes e verifica bridge/preload/IPC, o caminho
  que uma atualização de Chromium/Node/Electron pode quebrar.

### Alterado (React 19)

- `react` e `react-dom` 18 → 19, com `@types/react` e `@types/react-dom`
  acompanhando. Nenhuma alteração de código foi necessária: o renderer já
  usava `createRoot` de `react-dom/client` e não havia nada do que a v19
  removeu — sem `ReactDOM.render`, `forwardRef`, `propTypes`,
  `defaultProps`, refs por string, `react-dom/test-utils` ou `useRef()` sem
  argumento.
- Validado com typecheck, ESLint, os 237 testes com os limites de
  cobertura, o build e a suíte E2E do Playwright — esta última subindo o
  Electron de verdade e exercitando a bridge de IPC em dois starts.

### Corrigido (lint)

- `@eslint/js` passou a ser declarado em `devDependencies`. O
  `eslint.config.js` sempre o importou, mas o pacote nunca esteve no
  `package.json` — resolvia por acidente, via hoisting da dependência
  transitiva do ESLint 9. A tentativa de subir para o ESLint 10, que deixou
  de arrastá-lo, derrubou o lint inteiro com `ERR_MODULE_NOT_FOUND`. O
  mesmo aconteceria com qualquer mudança de hoisting do npm.

### Alterado (Vitest 4)

- `vitest` e `@vitest/coverage-v8` 3 → 4. `coverage.all` foi removido na v4;
  o `coverage.include` que já existia é o substituto oficial, então o conjunto
  medido não mudou — os mesmos 37 arquivos, os mesmos 237 testes.
- Os limites de cobertura foram re-baseados: linhas 81 → 75, statements
  81 → 71, ramos 76 → 64 (funções seguem em 59). **Não houve perda de
  cobertura.** A v4 tornou o `experimentalAstAwareRemapping` o único método
  de remapeamento, e com isso o denominador passou a ser real: o v3
  reportava aproximação por linha para tudo (`statements == lines == 5469`),
  enquanto o v4 conta 2508 statements, 2047 ramos (+27%) e 736 funções
  (+137%). As porcentagens caíram porque as de antes estavam infladas por
  linhas não executáveis contadas como cobertas. As margens sobre o valor
  medido são as mesmas de antes.

### Alterado (majors de ferramental do Hub)

- `@types/node` 20 → 26, `globals` 15 → 17, `jsdom` 29 → 30 e
  `@testing-library/jest-dom` 6 → 7. Typecheck, ESLint, os 237 testes com os
  limites de cobertura e o build passam sem nenhum ajuste de código.
- `apps/hub/package.json` passou a declarar `engines.node`
  (`^22.22.2 || ^24.15.0 || >=26.0.0`). O jsdom 30 impõe esse piso e o
  `node:22-slim` do CI o satisfaz por estar em v22.23.2 — por sorte, não por
  contrato. Declarado, um Node abaixo do piso avisa na instalação em vez de
  falhar de forma obscura no meio da suíte.

### Adiado (registrado em renovate.json)

- **Electron 44**: o E2E de ciclo de vida falha 3/3. Após o primeiro exit,
  a segunda abertura do mesmo `user-data-dir` perde o single-instance lock e
  não cria `BrowserWindow` (`firstWindow()` expira em 30 s). Typecheck,
  lint e unit tests passam; só o E2E que reutiliza perfil real revelou a
  regressão. Quarentenado em `<44` até uma versão 44.x passar dois starts
  sequenciais com o mesmo perfil.
- **Vite 8 / `@vitejs/plugin-react` 6**: o `electron-vite@5.0.0`, último
  estável, declara peer `vite ^5 || ^6 || ^7`; o suporte a 8 só existe no
  `6.0.0-beta`. O toolchain de build de um app publicado não vai depender de
  beta. Destravar quando o electron-vite 6 sair estável.
- **TypeScript 7**: `typescript-eslint@8.68.0` declara peer
  `typescript >=4.8.4 <6.1.0` e ainda não há major com suporte.
- **`eslint-plugin-react-hooks` 7**: ativa as regras do React Compiler e
  acusa 17 erros em 13 arquivos do renderer (15 de `set-state-in-effect`,
  1 de `refs`, 1 de `purity`). É refatoração de efeitos, não bump — fica
  para MR próprio.
- **ESLint 10** (e `@eslint/js` 10): acoplado ao item acima. O primeiro
  `eslint-plugin-react-hooks` que aceita `eslint ^10` é o 7.1.1, e não há
  versão-ponte — 5.2.0, 6.1.1 e 7.0.0 param todos em `^9`. Subir o ESLint
  exige zerar antes os 17 achados do React Compiler.

### Corrigido (CI)

- `ELECTRON_SKIP_BINARY_DOWNLOAD` era letra morta nos três jobs que a
  declaravam. O Electron 42 deixou de publicar script de instalação — o
  binário passou a ser baixado sob demanda por `index.js` — e a variável
  não é mais lida em lugar nenhum do pacote. Na prática o `hub-e2e` puxava
  ~100 MB de rede no meio de um `test()`, contando contra o timeout de 45 s
  e transformando uma falha de download em timeout de teste. Agora o job
  chama `npx install-electron` no `before_script`, e a falha de rede aparece
  como falha de setup. `package-linux` nunca dependeu da variável: o
  electron-builder resolve a distribuição pelo próprio `@electron/get`, em
  cache separado de `node_modules/electron/dist`.

### Alterado (dependências)

- Toolchain do CI atualizado: Alpine 3.22 → 3.24, Trivy 0.72 → 0.74,
  Renovate 43.260 → 43.288 e novos digests para `archlinux:base-devel`,
  `node:22-slim`, `debian:13-slim`, `python:3.14-slim` e `gitlab-org/cli`.
  Todos os digests foram reconferidos contra o registry antes do commit.
- Dev-deps Python: coverage 7.15.1 → 7.16.0, mypy 2.2.0 → 2.3.1,
  ruff 0.16.2 → 0.16.6. `mypy src` e `ruff check/format` seguem limpos.
- Runtime embarcado: yarl 1.24.2 → 1.24.5 e idna 3.18 → 3.19. Ambas dentro
  do intervalo exigido pelo aiohttp 3.14.3 (`yarl<2.0,>=1.17.0`).
- Android: AGP 9.3.1 → 9.3.2 e wrapper do Gradle 9.5.1 → 9.7.1 (checksum
  SHA-256 conferido em services.gradle.org). Resolve o aviso
  `AndroidGradlePluginVersion` do lint; `testDebugUnitTest`, `lintDebug`,
  `assembleDebug` e o relatório de cobertura foram executados localmente.
- Hub: electron 42.9.3 → 42.10.0, lucide-react 1.33 → 1.34 e
  typescript-eslint 8.67 → 8.68 (todos dentro dos intervalos já declarados).

### Corrigido (build)

- A imagem de `.python-base` voltou a ser fixada no PISO da matriz suportada
  (3.11), agora em `python:3.11.16-slim`. A proposta automática do Renovate
  promovia o template inteiro para `python:3.14`, e como `pytest`, `ruff` e
  `mypy` herdam dele, a única prova de que `requires-python = ">=3.11"`
  continua verdadeiro desapareceria — `pytest-versions` já cobre o topo da
  matriz, então os dois jobs passariam a testar exatamente a mesma versão.
  `renovate.json` ganhou uma regra `allowedVersions: "<3.12"` restrita a
  `base.yml`/`build.yml` para que a promoção não seja reproposta.
- `portable-python` também permanece em 3.11.x, alinhado ao CPython que
  `tools/prepare_python_runtime.sh` embarca nos pacotes desktop Linux.
- Removida a entrada morta `electron@42.9.3` de `allowScripts`: o Electron 42
  não publica mais script de instalação (o binário é baixado sob demanda por
  `index.js`), então o pino não cobria nada e apenas apodrecia a cada bump.
  As três entradas restantes foram verificadas contra a árvore real e o
  instalador não reporta nenhum script sem revisão.

## [1.7.4] - 2026-08-23

### Corrigido

- As prateleiras temáticas passaram a receber os canais das fontes que nenhum
  profile lista. `config/profiles.json` cura cada prateleira por fonte e o
  allowlist só cresce à mão: 54 fontes descobertas depois (~7,6 mil canais,
  entre elas `br-galsfw-live` e `br-xkzin-02`) caíam apenas em "Todos".
  Era por isso que Esportes exibia **um** SporTV enquanto a busca global achava
  33, e nenhum Premiere. A repescagem reaproveita as mesmas palavras-chave dos
  profiles temáticos, ignorando só o allowlist de fontes (Esportes: 36 → 389
  grupos; SporTV 1 → 3 cards com todos os feeds; Premiere 0 → 8 cards).
- O teto `max_entries` continua valendo na repescagem, mas conta CARDS em vez de
  entradas e nunca parte uma família já exibida: sem isso, o orçamento da
  prateleira era gasto pelas variantes de um mesmo canal e SporTV 4 / SPORTV
  PLUS sumiam no meio da lista.
- Número de canal com zero à esquerda deixou de criar card paralelo:
  "Sportv 01" é o SporTV e "Sportv 02" é o SPORTV 2 (mesmo para "Espn 01",
  "Cazé TV 01", "Canal Goat 01"). "Premiere Clubes", "Premiere 1",
  "Premiere 01 Clubes" e "Premiere FC" passaram a ser um grupo só.
- A busca por grupos passou a comparar também os títulos das variantes e a
  marca. O card mostra uma grafia só, então procurar "clubes" (card exibido
  como "Premiere 1") ou "sportv 01" não achava nada.
- O filtro de marca da sidebar passou a ser resolvido no servidor
  (`/api/channel-groups?brand=`). Filtrando apenas as páginas já baixadas, uma
  prateleira com centenas de grupos mostrava um único SporTV e parava de
  paginar — o sintoma que abriu esta investigação.
- A sigla de país no fim do nome passou a ser reconhecida como edição, e não
  como parte da marca: "Dazn 01 Br" e "Dazn 01 Pt" seguem em cards separados,
  mas sob uma única emissora DAZN. Antes cada edição virava uma marca própria
  ("DAZN 1 BR", "DAZN 1 PT") e o filtro da sidebar exibia nove itens de um card
  cada. Nome por extenso continua sendo nome ("TV Brasil", "RTP Portugal").
- O carimbo de idioma/gênero/provedor antes da barra deixou de virar nome de
  canal: "MIXER | ESPN" é o ESPN daquela fonte, não um card órfão. Quando o
  carimbo é país ("AR | SEE TV"), ele agora vira edição em vez de ser
  descartado, e casa com a grafia "AR: SEE TV". "ADN | CL" (nome + país, no
  sentido oposto) segue intacto.
- As duas grafias do canal 1 de uma família numerada passaram a cair no mesmo
  card. Uma fonte escreve "Dazn 01…Dazn 05" e outra "Dazn 1…Dazn 5"; os canais
  2 a 5 já casavam, mas o 1 rachava em dois. A fusão exige evidência no
  catálogo (o mesmo nome precisa aparecer com zero à esquerda), então "Arte 1",
  "RTP 1" e "RAI 1" — que são nome próprio — continuam separados do "Arte", do
  "RTP" e do "RAI".

### Corrigido (Android)

- O app agrupava o catálogo local com uma cópia defasada da regra do backend:
  `ChannelGrouping.kt` usava o nome-base como chave, sem país, sem pontuação
  normalizada e sem os apelidos de marca. O mesmo canal rendia cards diferentes
  no desktop e no celular. O port foi realinhado e a fixture
  `tests/fixtures/channel_grouping_parity.json` — 428 títulos do catálogo real
  — agora é lida pelas duas suítes: divergir quebra Python e Kotlin ao mesmo
  tempo. Regerar com `tools/gen_grouping_parity_fixture.py`.
- Título com emoji, CJK, hangul ou cirílico deixou de ser destruído na leitura.
  A correção de mojibake usava a substituição padrão do Java, que troca por `?`
  todo caractere fora do cp1252: "Cazetv 🇧🇷⚽" chegava como "Cazetv ????" e os
  programas da mesma emissora ("KBS 신사와 아가씨", "KBS 무슨일이") colapsavam
  todos no card "KBS". Agora o encode precisa ser sem perda, como no Python.
- A chave de grupo perdia nomes não-latinos porque o `\w` do Java é ASCII:
  "2004年春晚" virava "2004".
- A prateleira temática do app recebeu a mesma repescagem do backend — sem ela,
  o Android reproduzia o bug do SporTV mesmo depois do servidor corrigido.

### Desempenho

- `_channel_base_name`, `_channel_group_key`, `_channel_brand` e
  `_channel_display_name` agora são memorizados. Mesmo fazendo bem mais
  trabalho por refresh, o catálogo completo recarrega em 7,8 s (antes 8,3 s).

### Alterado

- Dependências do Hub atualizadas dentro do intervalo semver declarado
  (Electron 42.9.3, Playwright 1.62.1, hls.js 1.7.1, lucide-react 1.33.0,
  mpegts.js 1.8.2, postcss 8.5.26, typescript-eslint 8.67.0 e os `@types`).
  As trocas de major (React 19, Tailwind 4, Vite 8, Vitest 4, ESLint 10,
  TypeScript 7, Electron 43) ficam para migrações próprias — são breaking
  change e não cabem numa correção de agrupamento.

## [1.7.3] - 2026-08-23

### Corrigido

- A CI do Android passou a instalar `platforms;android-37.0`, o identificador
  realmente publicado pelo SDK para o `compileSdk = 37`.

### Nota

- A tag não publicou uma release: o gate de metadados bloqueou os artefatos
  porque seus manifestos ainda declaravam `1.7.2`. A distribuição íntegra das
  correções de agrupamento foi refeita como `1.7.4`; a tag falha não será
  sobrescrita.

## [1.7.2] - 2026-08-23

### Corrigido

- A playlist sincronizada do droplet passou a ser adotada como snapshot
  publicado. O sync gravava apenas `playlists/current/functional.m3u`, enquanto
  todo o catálogo servido resolvia pelo ponteiro `current.json`: o Hub servia
  uma geração de 23 dias atrás (14.968 canais) em vez da atual (20.764).
- A allowlist do proxy e o catálogo servido passaram a resolver a mesma
  playlist. Lendo arquivos diferentes, 20,9% dos canais listados pela UI
  respondiam 403 em `/hls-proxy` no modo web/PWA.
- O player DASH não derruba mais o boot do Hub. `dash.js` lança a string crua
  `MediaPlayer not initialized!` quando `destroy()` roda antes de
  `initialize()`; a exceção escapava do fallback como unhandled rejection e o
  canal ficava preto sem mensagem — acontecia ao abrir o app com um MPD no topo
  do histórico.
- O transcode de último recurso recodifica o vídeo quando a origem entrega
  H.264 corrompido. Com `-c:v copy` o defeito era propagado e o Chromium
  recusava os mesmos bytes (`bufferAppendError` / `MEDIA_ERR_DECODE`), fazendo
  o fallback falhar pelo mesmo motivo do caminho direto.

### Validado

- Sport TV 02 FHD e Premiere 01 Clubes FHD tocam pelo caminho direto; Sport TV +
  FHD (origem com bitstream danificado) toca pelo transcode em 1080p contínuo.
- Boot do Electron sem unhandled rejection; catálogo servido com 20.730 canais e
  zero bloqueios de proxy numa amostra de 200 URLs.
- 1.244 testes Python e 236 do Hub, Ruff, MyPy, ESLint, `tsc` e build passaram.

## [1.7.1] - 2026-08-20

### Alterado

- O catálogo v5 deduplica payloads textuais de origem, preserva consultas pela
  view compatível e remove payloads órfãos junto da retenção diária.
- Pipelines agendados e do Renovate foram roteados sem runners adicionais,
  evitando jobs duplicados e mantendo o custo mensal atual.
- Métricas de runs, retenção, diagnóstico e deploy ganharam gates mais estritos;
  o deploy agora confirma a versão realmente instalada no droplet.

### Corrigido

- Operações do catálogo e relatórios de performance passaram a distinguir runs
  completos, interrompidos e sem volume funcional, evitando conclusões otimistas.
- Escritas concorrentes no cache npm foram serializadas e o benchmark ruidoso
  ganhou uma única repetição controlada.

### Validado

- Migração v4→v5, idempotência, GC seletivo e equivalência de
  `source_reliability`/`catalog-cutover-status` cobertos; 1.230 testes, Ruff e
  MyPy passaram.
- Pipeline principal completou 20/20 jobs sem aumento de infraestrutura.

## [1.7.0] - 2026-08-13

### Adicionado

- A validação exaustiva ganhou um gate pós-publicação que audita integralmente
  fontes, EPGs XMLTV, listas, streams, perfis, logos e hashes. Qualquer falha
  restaura atomicamente o snapshot anterior e preserva a evidência do run.
- `streamworks epgs` valida os guias configurados, inclusive fontes privadas em
  `config/epgs.local.txt`, sem expor credenciais nos relatórios.
- O índice oficial do `tv-logo/tv-logos`, com cache por ETag e fallback stale,
  prioriza identidade exata por `tvg-id` antes do casamento textual por nome.
- Perfis aceitam `epg_groups`, permitindo anunciar apenas os guias regionais,
  temáticos e FAST úteis para cada playlist; perfis sem a opção mantêm o
  comportamento compatível de incluir todos os EPGs.
- Runs de catálogo abandonados após interrupção são recuperados automaticamente
  como falhos antes de uma nova execução.

### Alterado

- Preflight HTTP e probes `ffmpeg` passaram a trabalhar em lotes com orçamento
  explícito de memória, limites de processo e cache reutilizável. O volume do
  catálogo deixa de determinar o pico de RAM do droplet.
- Merge, resolução de identidade e persistência do catálogo foram linearizados;
  o staging diário é reconstruído por run para não acumular entradas de
  execuções anteriores.
- Retenção considera somente runs substantivos, remove fatos de runs
  incompletos, compacta resíduos SQLite e serializa backup, poda e rotação pelo
  mesmo lock global usado pelo pipeline.
- A curadoria ampliou a cobertura regional e FAST dos EPGs, separou guias por
  serviço e aposentou fontes integralmente testadas com rendimento zero ou
  falha HTTP persistente.
- Os nove cronjobs gerenciados agora têm contratos explícitos de concorrência,
  timeout, saída e notificação. O deploy normaliza scripts executados pelo cron
  para `root:root` antes de instalar o crontab.

### Corrigido

- Rollback sincroniza `playlists/current.json` e `playlists/current`, impedindo
  que clientes modernos e legados recebam gerações diferentes.
- A auditoria resolve o run pelo envelope autoritativo de `daily.json`, sem
  misturar sidecars de datas distintas quando uma execução cruza a meia-noite.
- Perfis removidos não sobrevivem no staging e restrições regionais voltaram a
  incluir as origens Nexus válidas.
- Estatísticas de fontes, merge e caches de identidade deixaram de fazer
  varreduras ou regravações quadráticas.
- O notificador Telegram só registra mensagens aceitas pela Bot API (`HTTP 2xx`
  e `ok: true`), escapa HTML, preserva quebras de linha e mantém a auditoria em
  `0600`. Backup, retenção, source-health e full-validation propagam falhas e
  notificam adiamento ou rollback corretamente.
- O backup verifica `quick_check`, gzip e o arquivo de ponteiro/playlists/
  snapshots antes de anunciar sucesso, e não deixa sidecars WAL/SHM residuais.
- O benchmark de escala do parser isola a medição de pausas não determinísticas
  do coletor geracional, sem alterar o comportamento de produção.

### Validado

- Full-validation real de 372.587 streams concluiu sem OOM: 1.653 fontes,
  56/56 EPGs XMLTV, 33/33 perfis não vazios, 12.300 logos acessíveis e 39/39
  hashes íntegros. O gate e o rollback automático foram exercitados.
- Depois da curadoria, o daily caiu para 48.229 streams normalizados, com apenas
  2.315 probes `ffmpeg`, 19.589 streams publicados, 33 perfis e zero OOM.
- Backup, retenção, watchdog, ownership, nove entradas cron e entrega Telegram
  foram auditados no droplet; 1.216 testes e todos os gates estáticos passaram.

## [1.6.0] - 2026-08-11

### Adicionado

- O catálogo unifica marcas de emissoras preservando a identidade de país de
  cada canal, e ganhou novas fontes ativas e seeds de descoberta.
- EPGs credenciados podem ser fornecidos via `config/epgs.local.txt`
  (gitignored), mantendo guias com credenciais fora do versionamento.
- Os controles do Hub no desktop e a navegação de canais ficaram mais claros,
  sem sobreposição com os controles nativos da janela.

### Corrigido

- O watchdog reconhece uma full-validation concluída no dia como publicação
  saudável quando ela é mais recente que o log do daily; assim não alerta
  falsamente por ausência do rodapé `status: ok`, sem ocultar uma falha de
  pipeline posterior.

### Alterado

- `androidx.security:security-crypto` atualizado de `1.1.0-alpha06` para a
  estável `1.1.0`.

## [1.5.0] - 2026-08-10

### Adicionado

- O catálogo versionado ganhou 10 fontes ativas: o índice global oficial do
  iptv-org, a lista mundial FTA do Free-TV, o recorte funcional do IPTV Nexus e
  sete playlists nacionais do iptv-ungeoblocked. Seis seeds cobrem os índices
  oficiais do TDTChannels e esses novos repositórios.
- Os EPGs oficiais do M3UPT e do TDTChannels complementam os guias brasileiro,
  português, global e Pluto já publicados.
- Entradas funcionais sem `tvg-logo` podem usar arquivos realmente presentes
  na árvore do `tv-logo/tv-logos`, com cache por ETag, referência fixada no SHA
  do upstream e fallback stale.

### Alterado

- O scanner de logos trabalha sobre `functional.m3u`, valida a assinatura real
  de PNG, JPEG, GIF, WebP, BMP, ICO, SVG, AVIF e HEIF e separa cobertura testada
  de itens fora do orçamento.
- O deploy acrescenta fontes versionadas novas ao `sources.txt` remoto sem
  reativar quarentenas, duplicar URLs ou apagar fontes operacionais, e reinicia
  o Control Room para não deixar módulos Python antigos residentes em memória.
- A full-validation remota usa o mesmo `daily` atômico do cron, com um único
  `run_id`, snapshot e ponteiro, mas cache novo, sem discovery, preflight,
  prefilter ou circuit breaker coletivo por host.

### Corrigido

- A sonda HLS agora testa a variante de um master e o segmento mais recente de
  playlists live, ignorando a última URI quando a leitura foi truncada. Isso
  elimina falsos `segment_http=404` por sondar o início expirado da janela.
- Streams não observados por circuit breaker ou host-prefilter são registrados
  como `skipped`, não como falha; ranking, quarentena, histórico, source-health
  e relatório HTML usam somente itens realmente testados no denominador.
- Downloads assíncronos preservam status HTTP, removem credenciais da URL ao
  montar Basic Auth e rejeitam HTTP 200 que não contenha playlist ou stream.
- Discovery passou a ser determinístico, conserva os candidatos anteriores de
  uma seed em falha temporária, não publica inventário vazio e materializa um
  manifesto HLS direto como um stream em vez de milhares de segmentos.
- O stderr do Hub desktop era dominado por ruído do Chromium que não indica
  falha (`error decoding stream` da VA-API, aviso de Vulkan no Wayland,
  `ProduceSkia` com mailbox inexistente, cache do Fontconfig). `streamworks
  desktop` agora filtra essas linhas e resume quantas omitiu;
  `STREAMWORKS_VERBOSE_GPU_LOGS=1` mostra tudo.
- Um MPD protegido por Widevine gerava dois erros de `KeySystem Access Denied`
  no log do renderer e ~35 s de espera até a mensagem final, porque a falha de
  DRM disparava o retry pelo proxy. O dash.js passa a logar só em nível FATAL e
  o erro de keySystem falha direto, com aviso explícito de DRM.

## [1.4.0] - 2026-08-06

### Corrigido

- A sincronização da playlist remota fazia uma única tentativa com timeout de
  60 s: um host lento prendia a thread pelo ciclo inteiro sem chance de
  recuperação. Agora são três tentativas com timeout escalonado (10 s, 15 s,
  30 s) e espera curta entre elas, mantendo o GET condicional por ETag e a
  playlist local intacta em qualquer falha. Códigos HTTP continuam definitivos
  — insistir neles só atrasaria o ciclo.
- Os pacotes Linux (AppImage, deb, rpm, pacman) instalavam um único ícone em
  `hicolor/1254x1254`, um diretório que o `index.theme` não declara: o lookup
  falhava e o lançador exibia o ícone genérico. O empacotamento agora publica
  os doze tamanhos padrão de 16 a 512, e o pacote AUR passou a instalar a mesma
  lista em vez de só o 128.
- `streamworks install` copiava os doze tamanhos para
  `~/.local/share/icons/hicolor`, mas o `index.theme` deixado ali por outros
  instaladores declarava só `256x256/apps`, então o ambiente ignorava os demais
  e reescalava um único arquivo. A instalação passa a declarar no `index.theme`
  local todo diretório de ícone presente.
- O ícone da bandeja ficava borrado em telas HiDPI porque só existia a versão
  de 32 px. As variantes `@2x` e `@3x`, que o Electron resolve sozinho, foram
  adicionadas.
- O `mipmap-anydpi-v33` do Android sobrescrevia o ícone na API 33+ sem declarar
  `<monochrome>`, quebrando os themed icons exatamente na plataforma que os
  introduziu; o `tools:ignore` mascarava o problema. O diretório foi removido e
  o `mipmap-anydpi` atende todas as APIs 26+. Dispositivos anteriores ao Android
  8.0, que não têm adaptive icon, ganharam PNGs de densidade e deixaram de ficar
  sem ícone.
- O transcode fMP4 do Hub morria em `transcode exited with code 255` ao
  recodificar áudio de input MPEG-TS corrompido: um único frame AAC truncado
  derrubava o decodificador e os pacotes sem PTS repassados por `-c:v copy`
  esgotavam o muxer. Os dois transcoders — o do processo principal do Electron e
  o segmentador HLS do Control Room — passaram a receber
  `-fflags +discardcorrupt+genpts+igndts+ignidx` e `-err_detect ignore_err`
  antes do `-i`, tolerando a corrupção e regenerando os timestamps.
- Quando o elemento `<video>` entrava em erro, o laço de append do mpegts.js
  continuava chamando `SourceBuffer.appendBuffer` e enchia o log de
  `HTMLMediaElement.error attribute is not null`. O player passou a escutar o
  evento `error` do elemento e a acionar o teardown que já existia.

### Adicionado

- Canais cujo áudio chega com timestamps sobrepostos agora são sinalizados. O
  `TSDemuxer` dispara um aviso por frame nessas fontes; em flood, o player
  mostra um banner dispensável sugerindo trocar de fonte, sem interromper a
  reprodução — antes o sintoma só poluía o log.
- `STREAMWORKS_HW_DECODE=0` força o decode de vídeo do Hub desktop por
  software. A VA-API continua ativa por padrão porque HEVC/H.265 depende dela
  em vários drivers Linux, mas em compositors wlroots o decoder repete
  `error decoding stream` para frames MPEG-TS quebrados; o playback já cai no
  transcode fMP4 e a variável serve a quem prefere silenciar o log ao custo de
  mais CPU.

### Alterado

- A lista de tamanhos de ícone passou a ter uma origem única em
  `tools/icon_sizes.sh`, consumida pelo gerador de assets, pelo empacotamento
  Electron, pelo pacote AUR e pelos testes.
- `packaging/linux/streamworks.desktop` foi removido: nenhum instalador o
  usava, apenas a validação da CI. O entry realmente escrito por
  `streamworks install` é que passa por `desktop-file-validate` agora.
- O `Comment` do lançador passou a ser o mesmo texto no pacote AUR, nos
  pacotes nativos e no `streamworks install`. O `Comment` declarado em
  `linux.desktop.entry` era descartado pelo electron-builder, que sempre
  sobrescreve o campo com `linux.description`; a description agora é uma frase
  de tooltip, sem jargão de implementação, e o resumo dos pacotes continua em
  `synopsis`. O entry gerado também ganhou `GenericName`.

## [1.3.1] - 2026-08-04

### Corrigido

- O cliente Android voltava silenciosamente às fontes embarcadas quando o
  endpoint publicava o catálogo sob um prefixo, como `/catalog` no droplet. A
  resolução dos chunks do manifesto v2 descartava o prefixo e o download batia
  em 404. O prefixo do endpoint agora é preservado e validado junto com host,
  esquema, porta e `run_id`.

## [1.3.0] - 2026-08-04

### Adicionado

- `streamworks snapshot-rollback` devolve a geração servida a Web, Electron e
  Android para um snapshot anterior sem reexecutar o pipeline. O ponteiro só é
  trocado depois de reconferir cada SHA-256 do manifesto, é dry-run por padrão
  e registra `previous_run_id` para o roll forward.
- `streamworks release-canary` promove uma release em estágios de 5, 15 e 30
  minutos acumulados, comparando a trilha de eventos com os SLOs de
  `config/slo.json`. Pausa com saída 2 quando um estágio reprova, exige um
  mínimo de eventos para não promover sem tráfego e sabe reapontar
  `current.json` sozinho com `--auto-rollback`.
- Relatório de observabilidade que correlaciona boot, API e sincronização num
  único run_id, com SLOs explícitos por etapa.
- `tools/ci/android_resource_probe.sh` mede PSS de pico e médio, tráfego do UID
  e mAh do cliente Android em JSON versionado, sem URL, token ou conteúdo do
  usuário.

### Alterado

- A CI passou a exercitar Python 3.11 e 3.14, os dois extremos suportados.
- O smoke Android em emulador é bloqueante em tag e, desde esta versão, também
  em `main`: com o runner de KVM ele roda sozinho em ~12 min, então adiar a
  descoberta de regressão até a tag deixou de fazer sentido.

### Segurança

- `aiohttp` subiu para 3.14.3. O pin 3.14.1, entregue na 1.2.1, tinha
  PYSEC-2026-3545 (leitura fora dos limites no parser C ao montar mensagem de
  erro), PYSEC-2026-3546 (request smuggling em upgrade de WebSocket) e
  PYSEC-2026-3547 (frame com RSV1 aceito sem `permessage-deflate` negociado).

### Corrigido

- O crawler de descoberta aceitava links `github.com/<dono>/<repo>/blob/...`,
  que devolvem HTML em vez de playlist, e não desescapava entidades HTML nos
  candidatos. Sete fontes falhavam em toda rodada por isso.
- O guard do smoke de emulador procurava `INSTRUMENTATION_CODE: -1`, que o
  `am instrument` só emite no formato cru (`-r`); com a saída legível o job
  reprovava mesmo com o teste passando.
- O probe de recursos devolvia bateria nula justamente em hardware: com o cabo
  USB ligado o framework se considera em carga e zera o drain por UID. Agora
  emite `dumpsys battery unplug`, restaura com `battery reset` num trap e
  publica `battery_unplugged` no JSON.
- O hub importava `iptv_events` antes de ajustar `sys.path` e não classificava
  avisos de boot.
- O benchmark de escala de parse comparava wall-clocks de dezenas de
  milissegundos e reprovou a tag `v1.2.1` com 9,2x sem regressão real. Passou a
  usar warmup e mediana de três execuções, e `python-benchmarks` voltou a ser
  gate bloqueante na CI.
- A taxa de sucesso do Telegram, do gate de qualidade e dos alertas de
  degradação dividia pelo pool inteiro, jogando no denominador os streams que o
  circuit-breaker pulou sem testar. Entre 01/08 e 03/08 esses pulados variaram
  de 1326 a 2193 por run e sozinhos moveram a taxa de 52,4% para 49,1%,
  enquanto a saúde por stream testado ficava entre 53,4% e 54,9%. A taxa passou
  a usar só os streams testados e os não testados viraram uma linha própria da
  notificação; `checked_entries` continua sendo o pool que alimenta o baseline
  de volume.
- O prefiltro por host nunca disparava em produção: o limiar padrão exigia 5000
  URLs por host e o maior host do catálogo tinha 442. Baixado para 150, que
  cobre a cauda pesada (8 hosts, 2098 URLs em 03/08) gastando 25 sondas por
  host candidato.
- Streams pulados sem teste gastavam a mesma carência de histerese de uma falha
  real e saíam do funcional em 2 runs sem que nada tivesse sido testado. Agora
  têm carência própria (`IPTV_UNTESTED_GRACE_RUNS`, 6 runs ≈ 3 dias), com teto
  preservado para que host morto de vez não fique publicado para sempre.
- `publish_status.write_status` aceita `process_commands`, o que remove a
  dependência da tabela de processos real no teste de status.

### Validado

- O smoke de emulador passou num pipeline real do GitLab, no runner com KVM.
- Consumo em hardware (Moto G7, SDK 35, 300 s da primeira sincronização): PSS
  de pico 293 MiB, médio 169 MiB, 2,7 MiB de rede e 29,4 mAh — cerca de 353 mA
  de dreno médio, ou ~8 h contínuas na bateria de 3000 mAh.

## [1.2.1] - 2026-08-02

### Corrigido

- O player Android interrompe fontes que permanecem em buffering por 18
  segundos e avança automaticamente para a próxima variante, evitando spinner
  infinito em fontes que aceitam a conexão mas não entregam mídia.
- A configuração de endpoint e token do catálogo remoto permanece acessível
  pelo topo do catálogo mesmo depois que um snapshot em cache foi carregado.

### Validado

- APK oficial e correção foram exercitados em Moto G7 com Android 15: catálogo
  offline, rotação, background, PiP, perda/recuperação de rede e reprodução HLS,
  DASH e MPEG-TS passaram no hardware físico.

## [1.2.0] - 2026-08-02

### Adicionado

- Catálogo v2 incremental: manifesto com ETag e `run_id`, chunks imutáveis com
  tamanho/SHA-256, gzip, retenção de duas gerações e fallback compatível para v1.
- Autenticação separada e somente leitura do catálogo, com modo LAN explícito,
  rotação/revogação de tokens e armazenamento Android protegido pelo Keystore.
- Smoke Android obrigatório em emulador, cobrindo segredo criptografado e
  recriação do processo/UI; sincronização v2 usa temporário, limites e promoção
  atômica sem destruir o cache válido.
- Full-validation semanal com lock global, alerta de frescor e orçamento de 6
  GiB para `catalog.db`.

### Alterado

- Retenção do catálogo preserva 10 runs de fatos pesados e 60 runs de histórico
  de validação/fetch, evitando crescimento ilimitado sem perder a janela de F6.
- Métricas distinguem fetch direto, recuperação, backoff e falha real; validação
  atual e playlist publicada após histerese também aparecem separadamente.
- Player, validação, scanner de logos e callbacks da CLI foram divididos em
  fronteiras menores e testáveis.

### Corrigido

- Crashes e travamentos do playback no Hub, política do service worker, fallback
  automático limitado, clipboard seguro e agrupamento/nomes/gêneros de canais.
- Sincronização remota agora traz o snapshot publicado e resolve o ponteiro de
  forma portável.

## [1.1.22] - 2026-07-30

### Corrigido

- A retenção de snapshots agora protege somente o ponteiro ativo e o rollback
  imediatamente anterior. O `catalog-active.json` deixou de incorporar toda a
  cadeia histórica de `previous_pointer`, que fazia `snapshots-prune --keep 10`
  manter indefinidamente todos os snapshots já ativados; cadeias legadas são
  limitadas durante a poda e compactadas na próxima ativação.

## [1.1.21] - 2026-07-29

### Adicionado

- Fontes vindas do discovery agora usam backoff persistente e exponencial
  depois de três falhas reais, sem afetar `sources.txt`. Rodadas puladas não
  acessam rede ou mirror, podem reutilizar somente cache recente e voltam a
  tentar automaticamente; o estado usa chaves opacas e não guarda URLs.
- D10-LOGOS ganhou `logo_unmatched.json`, ranking sanitizado por país, título
  normalizado, volume e fonte para orientar aliases exatos de maior cobertura,
  mantendo fuzzy matching desativado.

### Alterado

- O probe ativo do `ffmpeg` passou a ter orçamento próprio de 30 segundos,
  ainda limitado pelo timeout geral. `IPTV_ACTIVE_PROBE_TIMEOUT=0` restaura a
  herança integral do timeout anterior.

### Corrigido

- Manifestos laterais `run-<UUID>.json` agora terminam em `completed` ou
  `failed`, com `finished_at` igual ao catálogo, inclusive quando a execução
  cruza a meia-noite; os estágios já registrados são preservados.
- O smoke do AppImage encerra todo o grupo Electron/backend e aguarda a remoção
  do perfil temporário, eliminando a corrida de cleanup observada no runner de
  release depois de o backend já ter iniciado corretamente.

## [1.1.20] - 2026-07-29

### Corrigido

- `fallback_successes` agora mede somente sucessos da segunda passagem
  contabilizada por `fallback_attempted`. Candidatos indexados adotados como
  primeira prioridade por streams sem logo explícita continuam em
  `indexed_matches`/`adopted_logos`, sem inflar a taxa de fallback.

## [1.1.19] - 2026-07-29

### Adicionado

- D10-LOGOS agora indexa a árvore real do `tv-logo/tv-logos`, com URLs presas
  ao SHA imutável, cache atômico, ETag, TTL e fallback stale. O matching
  conservador por país e alias exato entende títulos enriquecidos e `tvg-id`
  com sufixos de provedor, sem voltar a fabricar caminhos. Na playlist local,
  os candidatos existentes passaram de 1.127 para 3.088; entre streams sem
  logo declarada, de 106 para 321.
- Hosts de logo com amostra mínima, zero sucesso e somente falhas definitivas
  compactam observações redundantes depois de preservar o cache por URL e uma
  amostra auditável. O relatório expõe origem, entradas, SHA e erro do índice,
  matches, hosts 0% e observações suprimidas.

### Corrigido

- O pacote Electron agora declara `desktopName=streamworks.desktop` e sincroniza
  o nome Linux gerado. Isso alinha o `app_id`, o arquivo
  `streamworks.desktop` e `StartupWMClass=streamworks`, eliminando o aviso do
  Electron Builder e permitindo que o desktop associe a janela ao launcher.

## [1.1.18] - 2026-07-27

### Corrigido

- O orçamento do snapshot agora usa exatamente a serialização do corpo HTTP.
  A implementação anterior media JSON compactado enquanto o endpoint enviava
  separadores com espaços, subestimando o payload em quase 1 MiB no catálogo
  real. Um teste de servidor compara o orçamento ao `Content-Length`.
- O lockfile do Hub voltou a registrar a versão real de dependências aninhadas;
  o bump anterior havia alterado metadados de `brace-expansion` sem mudar o
  tarball e sua integridade.
- Dependências de empacotamento vulneráveis foram atualizadas, incluindo
  Electron Builder 26.15.3, `builder-util-runtime` 9.7.0, PostCSS 8.5.23 e
  `tar` 7.5.22. A auditoria de dependências de produção não encontra falhas.
- O pacote AUR agora declara `glibc`, `zlib` e `hicolor-icon-theme`, todas
  exigidas em tempo de execução e detectadas pela validação do pacote.

## [1.1.17] - 2026-07-27

### Corrigido

- **O snapshot publicado estava a 1,7 MiB de derrubar todos os clientes**
  (M3-SIZE-BUDGET). O Android recusa qualquer snapshot acima de 64 MiB e o
  payload real estava em **62,3 MiB** — 97% do teto, sem nenhum aviso. O
  endpoint passou a servir só os campos que `ChannelGroup`/`ChannelVariant`
  declaram no cliente: `logo_candidates` e `catalog` sozinhos somavam ~30 MiB
  que trafegavam e eram descartados no parse. **62,3 MiB → 16,7 MiB (-73%)**.

### Adicionado

- Orçamento de tamanho do snapshot (M3-SIZE-BUDGET): `catalog_snapshot_budget()`
  mede os bytes reais do payload servido, `GET /api/catalog-snapshot-budget`
  expõe o resultado (capability `catalog_snapshot_budget`),
  `tools/check_snapshot_budget.py` avisa em 48 MiB e falha em 56 MiB, e o
  watchdog do droplet alerta no Telegram. Um teste de contrato lê o
  `Models.kt` do Android e falha se a allowlist do servidor divergir do modelo
  do cliente, para que um campo novo não seja podado silenciosamente.

## [1.1.16] - 2026-07-26

### Adicionado

- **Android: endereço do Control Room configurável em runtime** (M2-ENDPOINT).
  A URL vinha de `-PstreamworksCatalogUrl` em tempo de build, o que só serve
  para o emulador — um dispositivo físico não alcançava o Hub sem reinstalar o
  APK. Agora há um painel na tela de sincronização para informar, editar e
  remover o endereço, com a URL persistida entre reinícios. A validação recusa
  esquema fora de http/https, host ausente, porta fora de faixa, query,
  fragmento e credencial embutida; `http://` exige marcar explicitamente
  "rede local sem TLS", para não haver downgrade silencioso de `https://`.
  Sem endereço, o app continua standalone com as fontes embarcadas, e o painel
  mostra em qual dos dois modos está. O valor de build virou apenas semente da
  primeira execução, preservando instalações existentes.
- `tools/check_android_release_config.py` (M2-RELEASE-CONFIG) roda no job que
  empacota o APK/AAB e recusa a publicação quando a semente do endpoint é
  inutilizável: esquema não suportado, credencial embutida, `127.0.0.1`,
  `10.0.2.2` ou `localhost` (que não existem no dispositivo do usuário) e
  endereço com query. Também exige `networkSecurityConfig` e
  `allowBackup="false"` no manifest. Antes, uma configuração incoerente só
  aparecia depois de instalar o release.

- `catalog-prune --keep-runs N --dry-run/--apply` (D2) remove `stream_origins`,
  `channel_resolutions` e `logo_observations` de runs fora da janela e roda
  `VACUUM`. Antes só existia `catalog-compact`, que fazia apenas `VACUUM` e
  nunca removia linha alguma. `pipeline_runs` e `validation_results` ficam
  intactos de propósito: são a série que `source-reliability` (F6) e
  `catalog-cutover-status` leem. Abaixo de 7 runs o retorno traz um `warning`.
  Medido no droplet: **4,06 GB → 1,79 GB**, com 4,56 M linhas removidas.
- `tools/ci/host_block_remote.sh` (D5) roda `hosts-block --collapse --apply`
  diariamente às 20:00, sob o mesmo `flock` do pipeline, e resume no Telegram.
  `STREAMWORKS_HOST_BLOCK_APPLY=0` mantém o script em dry-run.
- Entradas de cron para o auto-block diário (D5) e para o `catalog-prune`
  semanal (segunda, 04:40, janela de 10 runs).

### Corrigido

- Meia-abertura nas duas camadas de circuito por host (D3). No
  `AdaptiveHostController`, vencido o cooldown uma única sonda decide o host —
  sucesso zera o estado, falha alonga o cooldown exponencialmente até 600 s.
  No `validate`, a cada `IPTV_HOST_CIRCUIT_PROBE_EVERY` (50) streams pulados
  de um host aberto, um vira sonda que pode fechar o circuito. Antes um host
  que colapsava ficava fora do run inteiro. `not_tested` caiu de ~7,3 mil para
  1.492 no primeiro run com a mudança.
- Histerese do playlist funcional (D4): um stream já publicado que cai por
  falha inconclusiva (timeout, conexão, 5xx, 429, circuit-breaker) permanece
  por até `IPTV_FUNCTIONAL_GRACE_RUNS` (2) runs; 404, 403 e conteúdo inválido
  continuam saindo na hora. O funcional oscilava ±10% entre execuções
  consecutivas. O estado (`data/functional_grace.json`) guarda hash de URL,
  nunca a URL com credencial. O relatório passou a separar `valid`
  (validação real, que alimenta a taxa de sucesso) de `published`.
- O cache de fetch expira em 7 dias (D6, `IPTV_FETCH_MIRROR_MAX_AGE_DAYS`).
  Um mirror de dez dias entrava no merge como se fosse do dia e escondia a
  indisponibilidade da fonte da quarentena. O log distingue "sem cache" de
  "cache expirado".
- Entradas que não são stream são descartadas (D7): por extensão de path na
  normalização (`is_non_stream_url`) e por `Content-Type` na validação
  (`image/*`, `application/pdf|zip|json`, `text/css` e afins). `text/plain`
  fica de fora de propósito, porque há servidor que entrega `.m3u8` assim.
  A entrada mais bem pontuada do QoS era um `qr_paypal.png`; o funcional e o
  `qos_best.m3u` publicados agora têm zero URLs não-vídeo.
- Falha definitiva deixa de ser reexecutada todo dia (D9): `invalid_definitive`
  passou de 24 h para 3 dias — quem define `IPTV_CACHE_TTL_INVALID`
  explicitamente continua no comando. `suggest_quarantine_trend` ganhou o
  `reason: dead` (0% em toda a janela), o único aplicado sem revisão humana.
- `qos`, `predictions` e `live_guide` saíram do payload embutido no relatório
  estático e do `latest.json`; cada um continua íntegro no seu próprio arquivo
  ao lado, e o `app.js` do dashboard nunca os lia de dentro do payload. No
  droplet: `index.html` **136 MB → 16 MB** e `latest.json` **114 MB → 1,9 MB**.
  Com o D1 medido em run completo (`daily.json` 177 MB → 385 KB), o diretório
  de relatórios do dia caiu de ~413 MB para ~67 MB.
- `catalog-prune` estava registrado só no parser de `iptv_pipeline`, mas o
  entrypoint `streamworks` roda o parser de `iptv_ops` — no droplet o comando
  falhava com `invalid choice`. Um teste de contrato passou a prender os
  comandos que o cron chama ao parser publicado.

## [1.1.14] - 2026-07-25

### Corrigido

- O gate `ruff` do CI passou a checar formatação também em `tests`
  (`ruff format --check src tests tools`). O escopo anterior cobria só
  `src tools`, então oito arquivos de teste acumularam formatação divergente
  sem que nenhum pipeline reprovasse. Os oito foram reformatados.
- `tools/check_release_metadata.py` passou a comparar o `pkgver` de
  `packaging/aur/.SRCINFO` com o restante dos manifestos e a exigir uma seção
  `## [versão] - data` no `CHANGELOG.md`. Antes o `.SRCINFO` só era conferido
  quanto à existência, e uma versão sem changelog passava pelo gate.
- `CLAUDE.md` agora documenta os mesmos comandos de validação que o CI executa
  (`ruff check src tests tools`, `ruff format --check src tests tools`).

## [1.1.13] - 2026-07-25

### Adicionado

- Página de Operações do Hub ganhou aba **Insights**: mostra a herança de
  logo entre canais irmãos (quantos streams ganharam cobertura sem nova
  requisição, D10) e a distribuição das categorias canônicas publicadas no
  `group-title` (top grupos com contagem e total de rótulos, D11). Dados vêm
  do novo endpoint `GET /api/run-insights`, que lê `logo_report.json` e
  `normalize.json` do último pipeline run.
- O player (VideoPlayer) exibe o gênero detectado ao lado do grupo canônico e
  revela o grupo cru declarado pela fonte no tooltip do badge quando ele
  difere do canônico.
- Os canais e grupos expostos pelos endpoints `/api/channels` e
  `/api/channel-groups` agora levam `genre` (`iptv-genre`) e `group_raw`
  (`iptv-group-raw`) preservados pela canonicalização.

## [1.1.12] - 2026-07-24

### Adicionado

- Categorias canônicas publicadas no `group-title` do M3U: a taxonomia de
  `classify_category` (19 gêneros em pt/en/es/de e scripts CJK/cirílico/árabe,
  mais país inferido por convenção de nome) passa a ser o rótulo público, em
  vez do grupo cru da fonte. O grupo original fica preservado em
  `iptv-group-raw` e o gênero em `iptv-genre`. No `functional.m3u` real, 540
  rótulos caíram para 130. Reverte com `IPTV_CANONICAL_GROUPS=0`.
- Herança de logo entre canais irmãos: o mesmo canal vindo de outra fonte
  herda a logo já verificada no run, sem nenhuma requisição nova. A identidade
  é título normalizado + país, então não mistura homônimos de mercados
  diferentes. Reverte com `IPTV_LOGO_SIBLING_REUSE=0`.
- Teto de descoberta por seed configurável (`IPTV_DISCOVER_MAX_LINKS`,
  padrão 1500); o índice do iptv-org saturava o teto anterior de 500 e
  truncava a descoberta. Seeds mortas (404/render JS) substituídas pelas
  versões `raw` do mesmo conteúdo.

### Alterado

- `CacheTtlPolicy.valid_hls` passou de 21.600 s (6 h) para 50.400 s (14 h).
  Com as duas janelas diárias do droplet (12 h de intervalo), o TTL antigo
  reprovava todo HLS válido duas vezes por dia — e o probe ativo responde por
  ~87% do custo de validação. O novo valor torna a rodada vespertina
  incremental sem alterar o caminho de código. Reverte com
  `IPTV_CACHE_TTL_HLS_VALID=21600`.

### Corrigido

- `daily.json`, `run-<run_id>.json` e `validation.json` não reembutem mais os
  sub-relatórios volumosos (`qos`, `predictions`, `live_guide`, `merge`,
  `normalize` etc.) já gravados ao lado. Coleções acima de 64 KiB (ou
  dicionários com mais de 200 chaves) viram um resumo `{omitted, kind, items,
  approx_bytes, see}` apontando o arquivo com o conteúdo integral. `daily.json`
  chegava a 182 MB por execução; o manifesto de estágios, reescrito a cada
  estágio, pesava 60 MB e tornava a regravação quadrática. Reverte com
  `IPTV_DAILY_REPORT_MAX_INLINE_BYTES=0`.

## [1.1.11] - 2026-07-22

### Corrigido

- A primeira sincronização remota de playlist pelo Control Room não falha mais
  quando o diretório operacional `playlists/current` ainda não existe no runtime
  empacotado; o pai é criado antes do rename atômico.
- O publicador de status restaura apenas a permissão de travessia (`0711`) em
  `data/`, permitindo ao Caddy alcançar `data/dashboard` sem liberar listagem
  ou escrita no diretório operacional.

## [1.1.10] - 2026-07-22

### Corrigido

- A primeira sincronização remota de playlist pelo Control Room não falha mais
  quando o diretório operacional `playlists/current` ainda não existe no runtime
  empacotado; o pai é criado antes do rename atômico.
- O publicador de status restaura apenas a permissão de travessia (`0711`) em
  `data/`, permitindo ao Caddy alcançar `data/dashboard` sem liberar listagem
  ou escrita no diretório operacional.

## [1.1.9] - 2026-07-22

### Adicionado

- Estatísticas comparativas por execução, fonte e host, com mediana histórica,
  tendência, variação absoluta/percentual e separação entre streams inválidos
  e não testados por circuit breaker.
- Cobertura operacional de sources, discovery, quarentena/revival, logos,
  catálogo, jobs HTTP, transcode e comandos do droplet.
- Guia de observabilidade com interpretação das mensagens Telegram, artefatos
  de diagnóstico e procedimento seguro de recuperação.
- Gate de CI com branch coverage, cobertura mínima de 87% e warnings Python
  tratados como erro.

### Alterado

- Pipeline passou a reutilizar discovery conforme agenda, limitar downloads,
  rejeitar páginas de erro e publicar snapshots/estatísticas com identidade de
  execução consistente.
- Control Room ganhou respostas compactas, proxy de logos/HLS protegido,
  sincronização remota atômica e shutdown escalonado de grupos de processos.
- Validação HTTP usa sessão compartilhada, orçamento adaptativo por host,
  retries limitados e verificação progressiva de manifests HLS.
- Dashboard e Hub exibem saúde comparativa, cache, fontes, hosts, logos e
  duração dos estágios sem propagar URLs privadas.

### Corrigido

- Históricos de validação corrompidos ou mal tipados não interrompem a execução
  atual nem produzem baseline enganosa.
- Backfill, promoção, rollback e cutover do catálogo falham fechados diante de
  evidência incompleta, caminhos fora de `data/raw` ou snapshots divergentes.
- Descritores de playlists e respostas `HTTPError` são fechados
  deterministicamente, evitando vazamento de arquivos e sockets em processos
  long-lived.
- Tipagem estrita do conector aiohttp e do relatório de cobertura de logos foi
  corrigida para Python 3.11–3.14 sem alterar o comportamento em runtime.

## [1.1.8] - 2026-07-21

### Adicionado

- Gate de CI para construir e importar o backend com o Python portátil real.
- Smoke do AppImage final que exige inicialização do backend e resposta válida
  de `/api/state` antes de permitir a publicação.
- Assinatura GPG obrigatória da release: `SHA256SUMS.asc` e `.asc` destacado
  do AppImage, com chave pública versionada em `packaging/keys/` e validada
  pelo `makepkg` via `validpgpkeys` no PKGBUILD do AUR.
- O pacote AUR instala também o comando `streamworks`, além de
  `streamworks-hub`.

### Alterado

- Player Android migrado das APIs deprecadas de Cast do media3
  (`CastPlayer`) para `RemoteCastPlayer.Builder`, sem mudança de
  comportamento.
- Arquivos portáteis da release reduzidos a `tar.xz` e `zip`; `tar` cru,
  `tar.gz` e `tar.bz2` eram redundantes.
- Artefatos de jobs de tag passam a expirar cedo; os assets permanentes vivem
  no package registry da release.

### Corrigido

- Pacotes Linux agora embarcam `aiohttp` e todas as dependências transitivas
  com versões fixas e ABI compatível com o CPython 3.11 portátil.
- A receita do runtime passa a invalidar o cache quando o arquivo de
  dependências muda, evitando reutilizar imagens Python incompletas.
- O Hub instalado via AUR, AppImage, DEB, RPM, Pacman ou arquivo portátil não
  entra mais em reinício contínuo com `ModuleNotFoundError: aiohttp`.

## [1.1.7] - 2026-07-20

### Adicionado

- Smokes Playwright para Web e Electron, incluindo recuperação durante boot,
  dois starts no mesmo perfil, bridge, token, IPC e bloqueio de navegação.
- Gate `hub-e2e` no GitLab CI com trace, screenshot e logs sanitizados somente
  em falha.
- Testes automatizados da política de segurança do Electron e do lifecycle do
  backend filho.

### Alterado

- `/api/state` agora serve apenas estado materializado, usa ETag/304 e suporta
  rajadas concorrentes com orçamento reproduzível de latência e memória.
- Boot Web compartilha a requisição em voo, cancela no unmount e usa polling
  sem sobreposição com backoff durante indisponibilidade.
- Preload Electron passou a CommonJS sandboxed; IPCs aceitam somente renderer
  local confiável, permissões são negadas por padrão e a CSP de produção não
  permite execução insegura.
- Dependências de desenvolvimento foram atualizadas para versões sem avisos do
  `npm audit`; scripts de instalação necessários estão aprovados por versão.

### Corrigido

- Service workers `file://` legados não quebram mais reaberturas do Electron.
- Readiness e shutdown do backend têm timeout, espera por SIGTERM e escalada
  controlada para SIGKILL, sem processo Python órfão.
- Testes do `VideoPlayer` não emitem mais warnings React `act(...)`, e o player
  não atualiza estado durante unmount.
- Inferência MyPy do fallback de `/api/stats` foi saneada sem alterar o contrato.

## [1.1.6] - 2026-07-20

### Adicionado

- Avanço contínuo do catálogo ativo após cada snapshot aprovado, com fallback
  seguro para shadow quando a evidência estiver inválida.
- Retenção automática de snapshots e relatórios, saúde semanal de fontes,
  adoção de logos acessíveis e comandos operacionais ampliados no bot.
- Métricas históricas de cache, blocklist, circuit breaker e itens não testados,
  com vigia de frescor e coerência do dashboard.

### Alterado

- Cache de falhas definitivas usa backoff progressivo para streams mortos
  crônicos, reduzindo sondas repetidas.
- Deploy preserva configuração mutável do droplet e mescla defaults versionados
  de hosts bloqueados sem reativar fontes em quarentena.
- Sincronização do droplet agora inclui dashboard detalhado e snapshots
  operacionais compactos.

### Corrigido

- Estrutura M3U renderizada é re-registrada após adoção de logos, mantendo a
  comparação semântica do cutover exata.
- `catalog-advance` está disponível em todas as superfícies da CLI.
- Operações mutáveis do bot usam o lock global durante toda a execução e não
  anunciam sucesso quando a CLI falha.
- Publicador de status associa corretamente início e término quando há duas
  execuções diárias no mesmo log.

## [1.1.5] - 2026-07-17

### Adicionado

- Catálogo SQLite v4 com exportação de candidato, comparação de contrato,
  promoção e ativação por ponteiro atômico (`catalog-export`,
  `catalog-compare`, `catalog-promote`, `catalog-activate`,
  `catalog-cutover-status`, `catalog-active-status`, `catalog-rollback`).
- Validação HTTP assíncrona com orçamento adaptativo por host.
- Inventário operacional de logos com cache, ETag/Last-Modified, limites por
  host e proteção contra SSRF.
- Cobertura de logos exposta no Hub (declaradas, acessíveis e candidatas).

### Alterado

- Cache de validação em lote agora é indexado para acelerar hits repetidos.

### Corrigido

- Revive de fontes saudáveis que estavam em quarentena.
- Endurecimento do launcher do droplet.
- Limite de tempo nas requisições de coleta de logos.

## [1.1.4] - 2026-07-14

### Alterado

- O watchdog agora acompanha fontes configuradas e descobertas, mantém estado
  auditável por fonte e faz sondas de quarentena em paralelo limitado.

### Corrigido

- Relatórios de fetch ausentes, inválidos ou desatualizados não apagam mais o
  estado de fontes ativas: geram um alerta único de cobertura parcial.
- Fonte ativa ausente do manifesto de fetch agora é reportada explicitamente.
- Falhas internas do vigia não são mais ocultadas pelo watchdog.
- A CI Android deixou de restaurar transforms do Gradle, evitando a corrupção
  de cache que derrubou os dois pipelines anteriores.

## [1.1.3] - 2026-07-13

### Corrigido

- Build de release Android falhava em `:app:packageRelease` com
  `Cannot invoke "Build_gradle.getReleaseKeystore()" because "this.this$0"
  is null` (job `package-android` da tag `v1.1.0`). O bloco
  `tasks.configureEach { doFirst { check(...) } }` capturava variáveis do
  objeto-script, incompatíveis com o configuration cache do Gradle;
  removido em favor da validação do CI e das mensagens próprias do AGP.
- Teste `HubPanel` quebrava a cada bump de versão por asserção com a
  string hardcoded (`'v1.1.0'`). Agora importa `VERSION` do próprio
  componente; o `VERSION` passou a ser exportado e a regex do checker de
  release acompanhou a mudança.

## [1.1.2] - 2026-07-13

### Corrigido

- Release não publicado. A tag `v1.1.2` falhou no `vitest` porque o teste
  `HubPanel` ainda referenciava a versão anterior; substituída por
  `v1.1.3`.

## [1.1.1] - 2026-07-13

### Corrigido

- Release não publicado. A tag `v1.1.1` foi criada com bump de versão
  incompleto e falhou no job `release-metadata`
  (`tools/check_release_metadata.py`); substituída por `v1.1.2`.

## [1.1.0] - 2026-07-12

### Adicionado

- Página de Operações no Hub para saúde do backend, validação, pipeline e Kodi.
- Documentação de contribuição, segurança, conduta e automação de releases.
- Preparação da distribuição binária `streamworks-bin` pelo AUR.
- Matriz de pacotes Linux/Android, checksums, SBOM e espelho binário público.

### Alterado

- Integração Electron–Python agora inicia operações por `src/iptv_ops.py` e
  acompanha cada execução por identificador próprio.
- Estado de jobs, cancelamento, restauração da interface e reinício do backend
  ficaram mais resilientes.
- Resposta de estatísticas passou a usar o ranking compacto.
- Pacotes Linux agora incorporam um runtime CPython 3.11 verificável.

### Corrigido

- Comandos de validação e pipeline quebrados após a reorganização de pastas.
- Autenticação por cookie com header Electron obsoleto.
- Configuração Tor, cancelamento por grupo de processos e respostas do Kodi.

## [1.0.0] - 2026-06-15

### Adicionado

- Primeira release pública do StreamWorks Hub, pipeline Python e aplicativo
  Android/Android TV.

[Não lançado]: https://github.com/bernardopg/streamworks/compare/v1.28.0...main

[1.28.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.28.0

[1.27.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.27.0
[1.26.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.26.0
[1.25.1]: https://github.com/bernardopg/streamworks/releases/tag/v1.25.1
[1.25.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.25.0
[1.24.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.24.0
[1.23.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.23.0
[1.22.1]: https://github.com/bernardopg/streamworks/releases/tag/v1.22.1
[1.22.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.22.0
[1.21.2]: https://github.com/bernardopg/streamworks/releases/tag/v1.21.2
[1.21.1]: https://github.com/bernardopg/streamworks/releases/tag/v1.21.1
[1.21.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.21.0
[1.20.0]: https://github.com/bernardopg/streamworks/releases/tag/v1.20.0
[1.15.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.15.0
[1.14.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.14.0
[1.11.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.11.0
[1.10.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.10.0
[1.9.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.9.0
[1.8.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.8.0
[1.7.6]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.7.6
[1.7.5]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.7.5
[1.7.4]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.7.4
[1.7.3]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.7.3
[1.7.2]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.7.2
[1.7.1]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.7.1
[1.7.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.7.0
[1.6.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.6.0
[1.5.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.5.0
[1.4.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.4.0
[1.3.1]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.3.1
[1.3.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.3.0
[1.2.1]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.2.1
[1.2.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.2.0
[1.1.22]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.22
[1.1.21]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.21
[1.1.20]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.20
[1.1.19]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.19
[1.1.18]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.18
[1.1.17]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.17
[1.1.16]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.16
[1.1.15]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.15
[1.1.14]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.14
[1.1.13]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.13
[1.1.12]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.12
[1.1.11]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.11
[1.1.10]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.10
[1.1.9]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.9
[1.1.8]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.8
[1.1.7]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.7
[1.1.6]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.6
[1.1.5]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.5
[1.1.4]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.4
[1.1.3]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.3
[1.1.2]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.2
[1.1.1]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.1
[1.1.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.0
[1.0.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.0.0
