# Addons

Addon é um serviço na internet que acrescenta catálogos, fichas, streams e
legendas ao StreamWorks. O protocolo é o mesmo do Stremio: um addon que
funciona lá instala aqui pela mesma URL. O desenho completo, com as regras de
segurança, está em [Addons: arquitetura](../architecture/addons.md).

O StreamWorks não distribui, recomenda nem embute addons. O que um addon
entrega é responsabilidade de quem o instalou.

## O que já funciona

| Recurso | Estado |
| --- | --- |
| Instalar por URL, ordenar, habilitar, remover | Hub (desktop e PWA) e CLI |
| Addon que pede configuração (`/configure`) e link `streamworks://addon` | Hub (desktop e PWA) e celular Android: [como funciona](#addon-que-pede-configuração) |
| Fileiras de catálogo e busca no Cinema | Hub (desktop e PWA) |
| Seções do Cinema: Animes, Doramas, Novelas, Novelinhas e Desenhos | Hub (desktop e PWA), Android e Android TV: [como funcionam](#seções-do-cinema). No Android elas ficam na aba Addons do Cinema, com ou sem servidor |
| Ficha do título, temporadas e episódios | Hub (desktop e PWA) |
| Tocar stream `url` (HTTP, HLS, DASH) no player do Hub | Hub (desktop e PWA) |
| Abrir `externalUrl` e YouTube fora do app | Hub (desktop e PWA) |
| Fontes dos addons na ficha de um filme do Cinema próprio | Hub (desktop e PWA), pelo id do IMDb ou do TMDB |
| Lista M3U ou conta Xtream do usuário, como addon | servidor, Hub (desktop e PWA) e celular Android: [como adicionar](#sua-lista-m3u-ou-conta-xtream). Aparece também na TV, que ainda não tem o formulário |
| Fontes do catálogo próprio num título de addon | Hub, Android e Android TV: título com id do IMDb que o VOD do StreamWorks também tem lista as fontes da casa primeiro |
| O catálogo do StreamWorks em outro app compatível | servidor: [como usar](#usar-o-catálogo-do-streamworks-em-outro-app) |
| Legendas de addon no player (SRT e WebVTT) | Hub (desktop e PWA), também para os filmes do Cinema próprio; Android e Android TV nos títulos de addon |
| Trocar de stream no player e cair no próximo quando um falha | Hub, Android e Android TV: os streams que tocam são as fontes do título |
| Aba Addons no Cinema do app Android e da TV, com o servidor | Android e Android TV: grade, busca, séries e reprodução com troca de fonte |
| Gerir addons pelo app Android (instalar por URL, habilitar, remover) | celular; a TV lista, habilita e remove. Exige o escopo `addons` no token do aparelho |
| Addons sem servidor (standalone) | sim, no Android: [veja abaixo](#android-sem-servidor) |
| Instalação na TV por QR ou código | servidor e Hub (desktop e PWA): [como enviar](#enviar-para-a-tv-por-código). A tela na TV ainda não ([ADD-05](../../.tasks/addons/ADD-05-android-tv.md)) |
| Torrents (`infoHash`): motor no servidor | sim, com o motor ligado (ADD-08, desligado por padrão): [como ligar](#motor-de-torrent). Sem ele, o stream aparece como indisponível |
| Torrents (`infoHash`): conta debrid | Hub (desktop e PWA), com a sua conta: [como usar](#conta-debrid). No Android ainda não |
| NZB (Usenet) | Hub (desktop e PWA), com conta TorBox ou Premiumize: [como usar](#nzb-usenet). No Android ainda não |
| AceStream (`acestream://`) | Hub (desktop e PWA), com um motor seu: [como ligar](#motor-acestream). No Android ainda não |

## Instalar

No Hub: **Configurações → Addons**, cole a URL do manifesto
(`https://…/manifest.json`) e escolha **Instalar**. O esquema `stremio://`
dos sites de addon também é aceito. Addon que pede configuração entrega uma
URL própria depois de configurado no site dele; é essa URL que se instala.

### Addon que pede configuração

Quando o manifesto declara `configurationRequired`, a URL de base não
entrega nada: o Hub não instala e mostra **Abrir página de configuração**.
A página do addon abre no navegador do sistema (no Electron) ou em outra aba
(na PWA), nunca dentro do app, porque é HTML de terceiro. Depois de salvar,
cole a URL do manifesto que a página gerar e toque em **Instalar**.

Addon instalado que declara `configurable` ganha o botão **Configurar**
(ícone de engrenagem): ele abre a página já com a configuração atual, e a
URL nova, instalada por cima, substitui a anterior. Essa URL costuma levar
token, por isso só sai para quem pode gerir addons (token de controle do Hub
ou aparelho com o escopo `addons`).

### Link de instalação

Um link preenche o campo de instalação; instalar continua sendo um toque, depois
de conferir o endereço:

- `streamworks://addon?url=<URL do manifesto, codificada>` abre o Hub desktop
  instalado pelo pacote (AUR, AppImage, deb). É o link que uma página de
  configuração pode oferecer no lugar do `stremio://`.
- `https://<servidor>/app/#/install-addon/<URL codificada>` faz o mesmo na
  PWA, inclusive por QR.
- No celular Android, `streamworks://addon?url=…` e os links `stremio://…`
  dos sites de addon abrem a tela **Addons** com a URL no campo. Um QR com o
  link, lido pela câmera do sistema, faz o mesmo. A TV não recebe links: no
  modo com servidor, o addon instalado pelo celular ou pelo Hub aparece nela.

### Enviar para a TV por código

Para instalar na TV sem digitar a URL no controle:

1. Na TV, abra a instalação por código. Ela mostra um código de 6 caracteres,
   que vale 5 minutos, e um QR quando o servidor sabe o endereço do Hub.
2. No Hub ou na PWA **do mesmo servidor**, abra **Configurações → Addons →
   Enviar para a TV** e digite o código. O QR abre essa tela com o código já no
   campo.
3. Cole o endereço do manifesto e toque em **Enviar para a TV**. O servidor
   confere o manifesto; se algo estiver errado, corrija e envie de novo com o
   mesmo código (até 5 vezes).
4. A tela avisa quando a TV instalar, ou por que ela não instalou.

O código só serve para enviar um addon, uma vez, e só a quem já pode instalar
addons. Depois de 10 códigos errados, o envio fica bloqueado por até 5 minutos.
Para o QR funcionar quando a TV usa o gateway, defina `STREAMWORKS_HUB_URL`
([configuração](../reference/configuration.md#addons)).

Pela linha de comando, na máquina que roda o servidor:

```bash
streamworks addons add https://addon.exemplo/manifest.json
streamworks addons list
streamworks addons disable <id>
streamworks addons enable <id>
streamworks addons refresh <id>
streamworks addons remove <id>
```

### Pelo aparelho Android

O app tem a tela **Addons** em Configurações (a engrenagem no topo). Todo
aparelho pareado vê a lista. Para instalar, habilitar e remover por ali, o token do aparelho
precisa do escopo `addons`, que não vem no token padrão:

- no Hub, em Configurações → Aparelhos, marque "Este aparelho pode instalar
  e remover addons" ao emitir o token;
- ou, na linha de comando: `streamworks device-token create --label celular
  --scope catalog --scope preferences --scope addons`.

No celular, cole a URL do manifesto e toque em Instalar. Na TV não há campo
de URL (o teclado do app não tem os sinais de uma URL): instale pelo celular
ou pelo Hub e o addon aparece na TV na hora, porque o registro é do servidor.
Escopo é fixado na emissão: para mudar, revogue o token e emita outro.

No servidor de publicação em Docker, o contêiner `control-room` não tem o
pipeline instalado e `streamworks addons` não roda nele. Use o módulo do
registro, que só depende da biblioteca padrão:

```bash
docker compose exec control-room python src/addon_registry.py add https://addon.exemplo/manifest.json
docker compose exec control-room python src/addon_registry.py list
```

Os títulos aparecem em **Cinema**, na seção "Dos seus addons". A ordem da
lista em Configurações define quem responde primeiro na ficha.

Na ficha, os streams vêm ordenados: primeiro o que toca no player, da melhor
qualidade para a pior; depois o torrent pelo motor do servidor, quando ele está
ligado, com o aviso de que o IP do servidor entra no enxame; depois o que abre
fora do app; por último os torrents sem motor.
Cada stream mostra a qualidade e o áudio (dublado, legendado, dual) quando o
addon informa. Fonte com cara de conteúdo adulto fica oculta, a menos que o
addon seja adulto e esteja liberado.

A ficha de um filme do **Cinema próprio** ganha "Mais fontes nos seus
addons" quando o título tem ficha do TMDB: o servidor pergunta a cada addon
pelo id que ele entende (`tt…` do IMDb ou `tmdb:…`).

### Seções do Cinema

No topo do Cinema há uma barra de cartões: **Tudo**, **Animes**, **Doramas**,
**Novelas**, **Novelinhas** e **Desenhos**. Só aparece a seção que tem alguma
coisa. O cartão mostra quantos títulos e quantas fileiras ela tem, com capas
da própria seção ao fundo.

Escolher uma seção filtra a tela inteira: as fileiras dos addons e a grade do
catálogo próprio passam a mostrar só o que é dela. Tocar em **Tudo**, ou de
novo na seção escolhida, volta ao Cinema completo.

No Android e na TV as seções ficam na aba **Addons** do Cinema, numa fileira de
botões, e filtram as fileiras dos addons e das suas listas. Sem servidor o
próprio aparelho separa os grupos da lista, com a mesma regra.

Um título entra numa seção por um destes caminhos:

| Caminho | Exemplo |
| --- | --- |
| O addon publica um catálogo de anime | Anime Kitsu, o "Top seeded" de animes do Torrent Catalogs |
| O catálogo do addon tem nome de seção | uma fileira chamada "Crunchyroll" ou "K-Drama" |
| A sua lista tem um grupo com nome de seção | `Series \| Dorama`, `Animes Dublados`, `Novelas`, `Filmes \| Animacao` |
| O catálogo próprio tem um gênero com nome de seção | `Dramas Curtos` e `Reels Shorts` são novelinhas |

- O título continua em Filmes e em Séries. A seção é mais uma porta.
- Canal ao vivo não entra em seção: um grupo de canais de anime segue em
  Canais.
- Na sua lista, cada seção vira uma fileira própria ("Animes", "Doramas"),
  com as séries e os filmes dos grupos dela.
- Um addon que já estava instalado ganha as fileiras de anime na próxima
  releitura do manifesto (até 24 horas) ou no botão de atualizar, em
  Configurações → Addons.

### Legendas

Com um addon de legendas instalado, o player mostra o botão **Legendas**
para títulos de addon e para os filmes do Cinema próprio. O servidor baixa a
legenda, converte SRT para WebVTT e a entrega ao player; a língua escolhida
vale para o próximo título que a tiver.

No Android e na TV, o botão de legendas do player liga a primeira legenda do
título (português vem na frente). Ainda não há escolha entre várias línguas.

## Conta debrid

Com uma conta sua na Real-Debrid, AllDebrid, Premiumize ou TorBox, um torrent
que o serviço já tem pronto toca como link comum, sem P2P neste servidor.

1. Copie a chave de API na página da sua conta no serviço.
2. No Hub, abra **Configurações → Addons → Contas debrid**, escolha
   **Definir** no serviço, cole a chave e guarde.
3. Escolha **Testar**: o Hub mostra se a conta está ativa e até quando.

A chave fica só no servidor. A tela mostra "Definida" ou "Ausente", nunca o
valor. **Trocar** substitui a chave e **Revogar** a apaga deste servidor; para
invalidá-la de vez, troque-a também no site do serviço. Quem prefere o `.env`
usa `REALDEBRID_API_KEY`, `ALLDEBRID_API_KEY`, `PREMIUMIZE_API_KEY` e
`TORBOX_API_KEY`; a chave definida no Hub vence a do `.env`.

O que esperar:

- O selo **Em cache** aparece quando o serviço confirma que tem o título.
  Real-Debrid e AllDebrid não informam isso: a fonte aparece sem o selo, e o
  player descobre ao abrir.
- Ao abrir, o player pede o link e mostra **Cancelar pedido** enquanto espera.
- Título fora do cache não é baixado para a sua conta: escolha outra fonte.
- O torrent que tocou fica na sua conta do serviço (menos na Premiumize). O que
  falhou ou foi cancelado é removido.
- Se o motor de torrent estiver ligado e o debrid falhar, o player passa a ele
  e avisa. Com o motor desligado, nada toca por P2P.
- O serviço vê o título e o endereço IP do servidor. Muitos limitam a conta a
  um IP por vez; o Hub desktop baixa pelo próprio computador.

Os quatro serviços ainda não foram conferidos com uma conta real: veja
[o que falta provar](../architecture/addons.md#não-provado-contra-o-serviço-real).

### NZB (Usenet)

Fonte com o selo **Usenet** toca pela mesma conta, na TorBox ou na Premiumize.
Real-Debrid e AllDebrid não aceitam Usenet; sem uma conta que aceite, a fonte
aparece indisponível, com o motivo.

- O serviço recebe o endereço do NZB, com a chave do seu indexador que houver
  nele. O Hub e os aparelhos não recebem esse endereço.
- A Premiumize não informa o que está pronto: um NZB que não está começa a
  baixar na sua conta e é removido em segundos. A TorBox só entrega o que já tem.
- "O endereço desta fonte venceu" aparece quando o servidor reiniciou: abra o
  título de novo.

## Motor AceStream

Com um motor AceStream seu, a fonte `acestream://` toca pelo servidor. O
StreamWorks não instala nem inclui o motor.

**Antes de ligar:** AceStream é P2P. O endereço IP da máquina do motor fica
visível a outros participantes da transmissão. O Hub mostra esse aviso na tela
de Addons e em cada fonte, e só abre uma transmissão quando você a escolhe.

1. Libere o host do motor no servidor, em `STREAMWORKS_ADDON_ALLOWED_HOSTS`
   ([configuração](../reference/configuration.md)), e recrie o Control Room.
   Se o servidor roda em Docker, `127.0.0.1` é o próprio contêiner: use o nome
   ou o IP da máquina do motor.
2. No Hub, abra **Configurações → Addons → Motor AceStream**, escolha
   **Definir motor** e informe o endereço, como `http://maquina:6878`.
3. Escolha **Testar motor**: o Hub mostra a versão, sem abrir transmissão.

A tela mostra só se o motor está definido. **Remover motor** apaga o endereço e
encerra o que estiver tocando. No `.env`, a variável é `ACESTREAM_ENGINE_URL`.

O que esperar:

- O começo leva até 45 segundos, enquanto o motor acha participantes; dá para
  cancelar.
- No máximo duas transmissões ao mesmo tempo
  (`STREAMWORKS_ACESTREAM_SESSIONS`). Fechar o player encerra a sessão; a
  esquecida é encerrada em dois minutos.
- O vídeo toca como está, sem conversão.
- O motor não foi conferido de verdade: veja
  [o que falta provar](../architecture/addons.md#acestream-e-nzb-add-21).

## Motor de torrent

Com o motor ligado, um stream de torrent toca como qualquer outro: o servidor
baixa o arquivo em ordem e o entrega por HTTP, com busca. Ele vem desligado.

**Antes de ligar:** o endereço IP de saída da máquina do motor entra no
enxame do torrent, visível para os outros pares. O Hub mostra esse aviso em
cada fonte P2P. Detalhes e limites em
[Addons: arquitetura](../architecture/addons.md#motor-de-torrent-no-servidor-add-08).

No servidor em Docker, a partir de `deploy/docker`:

```bash
docker compose --profile torrent up -d torrent
echo 'STREAMWORKS_TORRENT_URL=http://torrent:8090' >> .env
docker compose up -d --no-deps control-room
```

No Hub desktop, o motor é um contêiner só na própria máquina, e o Hub o
encontra pela variável de ambiente da sessão:

```bash
docker run -d --name streamworks-torrent-desktop --restart unless-stopped \
  --security-opt no-new-privileges:true --cap-drop ALL --cpus 1 --memory 768m \
  -e TS_PORT=8090 -e TS_DONTKILL=1 -p 127.0.0.1:18090:8090 \
  "$(grep -o 'ghcr.io/yourok/torrserver@sha256:[0-9a-f]*' deploy/docker/compose.yml)"
echo 'STREAMWORKS_TORRENT_URL=http://127.0.0.1:18090' \
  > ~/.config/environment.d/60-streamworks-torrent.conf
systemctl --user set-environment STREAMWORKS_TORRENT_URL=http://127.0.0.1:18090
```

Feche e abra o Hub para ele ler a variável. A porta fica só em `127.0.0.1`: a
tela do motor não tem senha e não deve aparecer na rede.

O que esperar:

- A fonte P2P aparece depois das fontes diretas e leva o aviso do enxame.
- O começo demora alguns segundos, enquanto o motor acha os pares.
- O arquivo toca como está: MP4 com H.264 e AAC toca no Hub; MKV, HEVC ou
  AC-3 dependem do aparelho.
- Um torrent por aparelho; parado por 15 minutos, sai do motor. Nada do filme
  vai para o disco.

Para desligar, tire a variável e pare o serviço (`docker compose stop
torrent`, ou `docker rm -f streamworks-torrent-desktop` no desktop).

### Verificar uma VPN opcional

O perfil padrão não configura VPN. Se o motor compartilha a rede de um
contêiner VPN, teste com mídia sintética em uma réplica isolada. Verifique
a saída pelo túnel e interrompa o túnel durante uma transferência. Observe
o tráfego recebido pela outra interface e tente também abrir uma conexão
nova. Nos dois casos os dados da mídia devem permanecer bloqueados até
o túnel voltar.

Uma regra que permite conexões já estabelecidas pode aceitar retransmissões
pela rota comum. Para WireGuard com IPv4 fixo, bloqueie na interface externa
os pacotes com origem no endereço interno do túnel antes dessa regra. No
Gluetun, as regras adicionais podem ser montadas em
`/iptables/post-rules.txt`. Reconfira o endereço e a ordem das regras após
recriar o contêiner ou trocar o perfil. Se houver IPv6, valide esse caminho
separadamente.

## Áudio, legenda, próximo episódio e progresso

- **Áudio preferido:** em Ajustes → Player (Hub) ou na tela Addons (Android),
  escolha Dublado ou Legendado. Na mesma qualidade, os streams com esse áudio
  vêm primeiro; dual áudio serve aos dois. O servidor ordena (`?audio=`).
- **Próximo episódio da mesma fonte:** o `bingeGroup` do stream que tocou um
  episódio fica lembrado por série. No episódio seguinte, o stream do mesmo
  grupo vem primeiro, com o selo "Mesma fonte do episódio anterior" no Hub
  (`?binge=`).
- **Legenda:** o Hub lembra a língua escolhida no menu de legendas. No Android,
  o botão de legenda liga na última língua usada e, a cada toque, passa para a
  próxima até desligar; na TV ele é alcançado com OK e ↑.
- **Progresso:** o ponto em que você parou é do título (`addon:tipo:id`), não da
  fonte: trocar de fonte ou abrir por outro addon retoma do mesmo ponto. No
  Hub, o título aparece em "Continuar assistindo" no Cinema.
- **Entre aparelhos:** pause num navegador ou no Hub desktop e continue no
  outro que usa o mesmo servidor. A posição chega ao pausar, ao fechar e a cada
  20 s; o outro aparelho a busca ao abrir a página, ao voltar para ela e a cada
  minuto. O app Android ainda não envia nem lê a posição.
- **Próximos episódios:** quando você termina um episódio, o seguinte aparece
  nessa fileira do Cinema. Se parou no meio, a série fica em "Continuar
  assistindo".

## Trakt e SIMKL

Opcional e desligado por padrão. Conectado, o servidor conta ao serviço quando
você começa, pausa e termina um filme ou episódio, e o Cinema mostra a sua lista
**Para assistir**.

1. Crie um aplicativo na sua conta do Trakt ou do SIMKL.
2. Em **Configurações → Ajustes → Segredos**, defina `TRAKT_CLIENT_ID` (e
   `TRAKT_CLIENT_SECRET`, se o Trakt lhe deu um) ou `SIMKL_CLIENT_ID`.
3. Em **Configurações → Biblioteca**, toque em **Conectar**, abra o endereço
   mostrado e digite o código. A sua senha não passa pelo StreamWorks.

| Regra | Detalhe |
| --- | --- |
| O que é enviado | Só título com id do IMDb ou do TMDB: os de addon que usam esses ids e os do catálogo com ficha. Canal ao vivo nunca é enviado |
| Assistido | A partir de 80%. Antes disso, parar conta como pausa |
| Serviço fora do ar | Os eventos esperam no servidor e saem quando ele volta, com a hora da entrega |
| Pausar ou sair | Desmarque a opção e nenhum pedido sai para o serviço. **Desconectar** apaga o token e a fila do servidor; revogue também o aplicativo no site do serviço |
| Lista "Para assistir" | Abre a ficha pelos seus addons, então precisa de um que conheça ids do IMDb |

O recurso foi testado com serviços sintéticos, não com contas de verdade.

## Exportar e importar a biblioteca

Em **Configurações → Biblioteca**. O arquivo JSON leva favoritos, progresso e a
lista de addons, sem endereço de stream, senha nem token.

- **Importar** mostra antes o que muda e só acrescenta: nada é apagado, e no
  progresso vale o registro mais novo de cada título.
- Addon configurado, com caminho próprio na URL ou criado a partir de uma lista
  sua vai só com o nome. Instale-o de novo com a sua URL.
- Favorito cujo canal não está no catálogo fica guardado no servidor e aparece na
  lista quando o canal voltar.
- Se não houver espaço para tudo, o que você já tem fica, e o resumo diz quantos
  itens do arquivo ficaram de fora.

## Sua lista M3U ou conta Xtream

O que todo player de IPTV aceita: você cola a sua lista ou a sua conta e o
conteúdo entra como um addon, com a mesma gestão (habilitar, ordenar,
remover).

1. Em **Configurações → Addons**, no quadro **Sua lista ou conta**, escolha
   **Lista M3U**, **Arquivo** ou **Conta Xtream**.
2. Dê um nome. Para a lista, cole a URL; para o arquivo, escolha o `.m3u` no
   computador; para a conta, informe o servidor (`http://servidor:porta`), o
   usuário e a senha. Lista e arquivo aceitam um guia XMLTV opcional.
3. **Adicionar.** O servidor baixa a lista na hora; uma lista grande leva até
   um minuto.

Os canais, filmes e séries aparecem no Cinema, em **Addons** (uma fileira de
cada), e na busca dos addons. No Android e na TV eles aparecem na aba
**Addons** do Cinema, lidos do mesmo servidor.

No celular Android o mesmo quadro fica em Configurações → **Addons**
e exige o escopo `addons` no token do aparelho. A TV mostra, habilita e
remove a lista, mas não a cria.

| Regra | Detalhe |
| --- | --- |
| O que é canal, filme ou série | Pelo endereço e pelo nome: `/movie/`, `/series/` ou arquivo de vídeo é filme; com `S01E02` no nome é episódio, agrupado pela série. O resto é canal |
| Atualização | A lista é relida a cada 12 horas, quando alguém a usa, e pelo botão de atualizar. Se a releitura falha, o conteúdo anterior continua valendo e o painel mostra o motivo |
| Limites | 8 listas, 300 mil itens e 256 MB por lista. A lista é lida aos poucos: carregar 200 mil entradas usa a mesma memória que carregar 10 mil |
| Credencial | A URL da lista (com usuário e senha) fica só no banco do servidor, com permissão restrita, e não volta em API, log ou mensagem de erro. O endereço de cada canal ou filme é a exceção: o painel põe usuário e senha no caminho, e o player precisa dele. Remover a lista apaga os itens e a credencial |
| Endereço | `http` é aceito (é o comum em listas) em servidor público. Servidor na rede local precisa estar em `STREAMWORKS_ADDON_ALLOWED_HOSTS`, como [addon na rede local](#addon-na-rede-local) |
| Conteúdo adulto | Grupos com nome de conteúdo adulto ficam fora das fileiras e dos filtros |
| Conta Xtream | Entra pela lista que o painel publica para a conta (`get.php`, formato `m3u_plus`). Um link `get.php` colado como lista M3U é tratado como conta |
| Arquivo | Enviado pelo Hub na LAN (até 256 MB), gravado no servidor aos poucos. Não é relido: para atualizar, envie de novo. Pelo gateway o envio não passa |
| Guia | O `url-tvg` do cabeçalho da lista, o endereço informado no formulário ou, na conta Xtream, o `xmltv.php` do painel. Ele se soma ao guia do servidor pelo `tvg-id` do canal: o player mostra o programa atual e o próximo. Só canais com `tvg-id` entram, e o endereço do guia (que leva a credencial) não sai do servidor |
| Programas anteriores (catch-up) | Na conta Xtream, canal com arquivo (`tv_archive` no `player_api.php`, até 7 dias) lista na ficha os programas que já passaram, pelo guia. Cada um toca pela URL `timeshift` do painel, no fuso que o próprio painel informa |

### Pluto TV

> **Sem canais no momento** (conferido em 2026-12-29): o Pluto TV mostra um aviso
> no lugar dos canais fora dos aplicativos dele. O StreamWorks reconhece o aviso,
> recusa o provedor novo e mostra o motivo no cartão de quem já o tinha. Se a
> origem voltar atrás, os canais voltam na releitura.

Em **Sua lista ou conta**, escolha **Pluto TV** e dê um nome; não há endereço
para colar. Canais, logos e guia vêm direto da origem, na região do servidor,
e cada abertura de canal usa uma sessão nova. Se a origem falhar, os canais já
carregados continuam e o motivo aparece no cartão, sem afetar os outros addons.

A opção só existe no Hub. O celular e a TV mostram e tocam o que o Hub criou.
Samsung TV Plus, Plex, Tubi e Roku Channel não entraram; o motivo está no
[levantamento](../architecture/addons.md#levantamento-das-outras-origens).

### Portal Stalker (experimental)

Alguns provedores entregam um endereço de portal e pedem o MAC do aparelho,
em vez de lista ou usuário e senha. É o portal Stalker (ou Ministra), o dos
aparelhos MAG.

1. No quadro **Sua lista ou conta**, escolha **Portal Stalker**.
2. Dê um nome, cole o endereço do portal (`http://portal:porta/c/`) e digite o
   MAC (`00:1A:79:…`). **Adicionar** lê os canais na hora; um portal com
   milhares deles leva alguns minutos, porque entrega poucos por página.
3. O portal entra **desligado**. Marque **Habilitado** no cartão dele para os
   canais aparecerem. Desligado, o servidor não fala com o portal, a não ser
   quando você toca em atualizar.

| Regra | Detalhe |
| --- | --- |
| O que entra | Canais ao vivo, por gênero, e o guia, se o portal tiver um. Filmes, séries e programas anteriores do portal ficam de fora |
| Link | O endereço de cada canal vence, então o servidor pede outro ao portal quando você abre a ficha, quando toca o canal e quando a transmissão cai |
| Credencial | O endereço do portal e o MAC ficam no mesmo banco das contas Xtream. Eles não voltam em API, log, nome de canal ou mensagem de erro, e o servidor recusa um nome de portal que os contenha. O link do canal é a exceção: quem o monta é o portal, às vezes com o próprio endereço e o MAC, e o player precisa dele |
| Logos | Logo hospedado no próprio portal não aparece, porque o endereço dele revelaria o portal |
| Uso ao mesmo tempo | Muitos portais aceitam um aparelho por MAC: tocar aqui pode derrubar o aparelho de verdade |

O recurso foi testado com um portal sintético, não com um de verdade.

## Seu servidor: Jellyfin, Emby, Plex ou WebDAV

Em **Configurações → Addons → Conectar Jellyfin, Emby, Plex ou WebDAV**. As
bibliotecas de filmes e séries viram fileiras no Cinema e entram na busca.

| Servidor | O que informar |
| --- | --- |
| Jellyfin / Emby | endereço e usuário com senha, ou uma chave de API (com o nome do usuário, se houver mais de um) |
| Plex | gere o código, digite-o em [plex.tv/link](https://plex.tv/link) e escolha o servidor. O código vale até 15 minutos |
| WebDAV | endereço da pasta de vídeos e usuário com senha, um token, ou nada se ela for aberta |

- **Servidor na rede local ou em `http`:** libere o host antes, como em
  [Addon na rede local](#addon-na-rede-local). No Plex, libere o IP dele.
- **Testar** confere sem salvar. No cartão, a tomada testa de novo, a chave troca
  a credencial (quando o token vence; as capas já salvas nos favoritos param de abrir) e a lixeira remove tudo, com a credencial.
- **Progresso:** o ponto em que você parou vai para o Jellyfin, o Emby ou o Plex
  ao pausar e ao fechar. O StreamWorks ainda não lê a posição que está lá.
- **Conversão:** o que o navegador não toca é convertido pelo servidor de origem.
  WebDAV só guarda arquivos: prefira MP4 com H.264 e AAC.
- **Nomes no WebDAV:** `Nome (2015).mp4` vira filme e `Série S01E02.mkv`, ou
  `Série/Season 01/S01E02.mkv`, vira episódio. Legenda com o mesmo nome
  (`Nome (2015).pt.srt`) aparece no player. A pasta é relida a cada 12 horas ou
  no botão de atualizar; os limites são 6 níveis e 20 mil arquivos.
- **SMB:** monte o compartilhamento e publique a pasta por WebDAV ou Jellyfin.
- **Android e TV:** as fileiras aparecem sem capa, e a ficha pede para atualizar o
  aplicativo: os títulos ainda não tocam.

Plex não encerra a sessão a pedido: depois de remover, revogue o StreamWorks em
**Aparelhos Autorizados** na sua conta. O que foi testado está em
[Servidores remotos](../architecture/remote-servers.md#o-que-foi-conferido-e-contra-o-quê).

## Onde ficam os dados

O servidor guarda os addons em `data/addons.db` (arquivo `0600`). A URL de um
addon configurado costuma carregar um token: ela fica só nesse banco e não
aparece na API, nos logs nem na interface. Cada máquina com servidor tem o
próprio registro: o Hub desktop guarda os dele, e o servidor que atende a PWA
e os aparelhos guarda os seus.

## Privacidade e limites

- O addon vê o endereço IP do servidor do StreamWorks e o título consultado.
- Só `https`. Endereço de rede interna, loopback e tailnet são recusados.
- Addon marcado como adulto fica oculto até você liberar em Configurações.
- Cinco falhas seguidas pausam o addon por 15 minutos; a lista mostra o
  motivo. Falhas no mesmo meio minuto contam como uma, para uma tela que pede
  várias fileiras de uma vez não pausar um addon por causa de um soluço.
- Até 32 addons, 500 itens por página e 200 streams por título.

### Addon na rede local

Um addon próprio em `http` ou em endereço interno precisa ser liberado no
servidor, pelo nome do host ou IP, separados por vírgula ou espaço:

```bash
STREAMWORKS_ADDON_ALLOWED_HOSTS="nas.lan 192.168.0.20"
```

A mesma lista libera os streams que esse addon entrega para a sonda e o
proxy do player.

## Usar o catálogo do StreamWorks em outro app

O próprio servidor é um addon. Um app compatível com o protocolo (Stremio e
derivados, ou outro StreamWorks) enxerga os filmes, as séries e os canais ao
vivo do seu catálogo instalando:

```text
https://<gateway>/catalog/addon/<token do aparelho>/manifest.json
```

1. Em **Configurações → Aparelhos**, emita um token só para esse app. O
   painel mostra a URL pronta com o token.
2. Cole a URL no outro app, onde ele pede o endereço do addon.

O addon entrega três catálogos (**StreamWorks · Filmes**, **Séries** e **Ao
vivo**, com busca e filtro de gênero), a ficha com a sinopse quando o
catálogo a tem, e os streams de cada título. Para filmes e séries que o
catálogo reconhece pelo id do IMDb, ele também responde nos títulos que
outro addon catalogou: a fonte do StreamWorks aparece na lista de streams
daquele título.

O que saber antes de usar:

- **A URL é a credencial.** Esses apps não mandam cabeçalho de autorização,
  então o token vai no caminho. Quem tem a URL lê o catálogo, com as URLs de
  stream como o app Android as recebe. Alguns apps guardam a lista de addons
  na conta deles, na nuvem: use um token só para isso e revogue-o em
  **Aparelhos** quando parar de usar.
- O token precisa do escopo de catálogo (o padrão). Revogado, o addon passa a
  responder 401.
- Títulos de gênero adulto não entram.
- Na mesma máquina do servidor, sem gateway, `http://127.0.0.1:8472/addon/local/manifest.json`
  responde sem token, como as outras leituras locais.
- O player é o do outro app: os recursos do player do StreamWorks (troca
  automática de fonte, proxy para o navegador) não vão junto. Stream que não
  é MP4 por `https` sai marcado como não tocável em navegador.

## Conferir um addon

Antes de instalar, ou para entender por que um addon não mostra o que devia:

```bash
streamworks addons check https://addon.exemplo/manifest.json
# no contêiner de publicação:
docker compose exec control-room python src/addon_registry.py check https://addon.exemplo/manifest.json
```

O relatório diz se o addon instalaria, o que o StreamWorks ignora nele
(recursos, tipos e catálogos que o app não usa, logo fora de `https`) e, com
uma amostra de cada recurso, quantos itens o addon mandou e quantos foram
aceitos. Nada é gravado: o addon não é instalado.

## Escrever um addon

[`tools/addon_sdk/example_addon.py`](../../tools/addon_sdk/example_addon.py)
é um addon completo em um arquivo, sem dependências: serve os vídeos de uma
pasta com catálogo, busca, ficha e stream com `Range`. Um `.srt` ou `.vtt`
com o mesmo nome do vídeo (`Filme.mp4` + `Filme.pt.srt`) vai junto como
legenda.

```bash
python tools/addon_sdk/example_addon.py --media-dir ~/Videos --port 7000
```

Instale `http://<host>:7000/manifest.json` com o host liberado como acima. O
contrato de cada resposta (campos lidos, limites e o que é descartado) está
em [Addons: arquitetura](../architecture/addons.md#contrato), e os vetores
em `tests/fixtures/addons/` mostram o que é aceito e o que é recusado.

## Android sem servidor

Sem servidor configurado (Conexões → **Usar standalone**), o app fala direto
com os addons e as listas:

- **Addons**, no menu, instala addon pela URL e adiciona lista M3U ou conta
  Xtream, como faria no servidor. O Cinema mostra só a aba **Addons**.
- A URL do addon e a da lista (com usuário e senha) ficam no aparelho,
  cifradas pelo Android Keystore. Os canais da lista ficam em arquivos na área
  privada do app, lidos aos poucos: uma lista grande não ocupa a memória.
- A rede da casa e o tailnet ficam bloqueados (`localhost`, `.local`, IP
  privado, inclusive por redirecionamento) até você tocar em **Liberar rede
  local**. Addon exige `https`, a não ser com a rede local liberada; lista e
  stream aceitam `http`.
- Legendas de addon são baixadas para o cache, convertidas para UTF-8, e lidas
  de arquivo pelo player (no máximo oito por título, português primeiro).
- O addon vê o endereço IP do aparelho, não o do servidor.
- Guia e programas anteriores (catch-up) das listas só existem pelo servidor.

