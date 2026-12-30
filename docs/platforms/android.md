# Android e Android TV

O cliente Android é nativo e local-first. Quando configurado, ele prefere o
snapshot completo publicado pelo Control Room; se o Hub não estiver disponível,
baixa as fontes diretamente, normaliza e agrupa canais no dispositivo. Em ambos
os casos mantém cache atômico e reproduz pelo Media3.

<p align="center">
  <img src="../assets/screenshots/android-inicio.png" alt="Tela inicial do app Android com continuar assistindo e destaques" width="30%" />
  <img src="../assets/screenshots/android-esportes.png" alt="Grade de canais de esporte no app Android, agrupados por emissora" width="30%" />
  <img src="../assets/screenshots/android-player.png" alt="Player do app Android tocando um canal ao vivo, com as fontes disponíveis" width="30%" />
</p>


Como cada tarefa do app é entregue e medida:
[android-delivery.md](android-delivery.md). Medições em aparelho:
[android-benchmarks.md](android-benchmarks.md).

## Modos conectado e standalone

O app tem dois modos e degrada de um para o outro sozinho:

| Modo        | Origem do catálogo                                | Quando entra                                          |
| ----------- | -------------------------------------------------- | ----------------------------------------------------- |
| Conectado   | Snapshot publicado pelo Control Room                | Há URL-base configurada e o contrato responde íntegro |
| Standalone  | Fontes embarcadas, baixadas e normalizadas no aparelho | Sem URL, ou falha de rede, manifesto ou contrato   |

A degradação é silenciosa e o cache anterior continua utilizável: o app só
substitui o catálogo local depois de receber uma geração completa e coerente.
URLs nunca entram no diagnóstico.

### Snapshot publicado opcional

Para uma build que consome o catálogo do Hub na LAN, informe a URL-base do
Control Room:

```bash
cd apps/android
./gradlew assembleDebug -PstreamworksCatalogUrl=http://192.168.1.10:8472
```

O app tenta primeiro o contrato v2 (`GET /api/catalog-v2/manifest` mais os
chunks referenciados, validados por hash e revalidados por ETag) e recai para
`GET /api/catalog-snapshot` (`streamworks_catalog_snapshot_v1`) quando o
manifesto v2 não está disponível. Chunks só são aceitos se a URL resolvida
permanecer sob `/api/catalog-v2/chunks/<run_id>/`, o que impede redirecionar o
download para outro host. Detalhes e matriz de testes em
[Contratos do catálogo](../reference/catalog-contracts.md).

Sem a propriedade, ou com o Hub indisponível, não há mudança de comportamento.

No aparelho, o cache do catálogo publicado tem três partes em `files/`:
`catalog.json` (o snapshot que abre offline), `catalog-v2-chunks/` (os chunks
do run atual, conferidos por SHA-256 e reaproveitados sem novo download) e
`catalog-v2-manifest.etag` (o ETag do manifesto e o run que ele descreve). O
`If-None-Match` só é enviado com o snapshot completo desse run em memória: se
o `catalog.json` não abre, o pedido vai sem o cabeçalho e o app refaz o
catálogo pelos chunks do disco.
Os chunks do run anterior saem quando todos os do run novo foram conferidos;
uma sincronização interrompida não apaga nada. O fallback v1 só é pedido
quando o manifesto responde 404, 406, 501 ou 503 (servidor sem v2) e é
decodificado em stream, com limite de 64 MiB contado nos bytes descomprimidos.
Falha no meio do v2 (chunk com erro, hash que não confere, manifesto inválido)
não cai no v1: o app mantém o catálogo que já tinha e mostra o motivo. Na
primeira instalação, sem catálogo nenhum, ele monta o catálogo pelas fontes
embarcadas, como antes.

#### Catálogo por país

No modo conectado, "Conexões" tem a opção **Catálogo**, com duas escolhas:
"Brasil" e "Todos os países". Cada escolha é um alvo de foco próprio, feito
para o D-pad (setas mudam de opção, OK escolhe, voltar é o da tela de
conexões) e para o toque; a navegação pelo controle ainda não foi conferida
na caixa. A opção só aparece com servidor configurado. Quem nunca escolheu
fica com "Brasil" na TV de tier `LOW` e com "Todos os países" em qualquer
outro aparelho; o celular não muda de comportamento. Enquanto não há escolha
gravada, esse padrão é decidido de novo a cada abertura do app. Na caixa de
1 GB o catálogo inteiro custa 143 MB de PSS e 10,5 s depois da tela inicial,
e o recorte do Brasil, 50 MB e 1,3 s ([benchmarks](android-benchmarks.md)).

Com "Brasil", o app pede `GET /api/catalog-v2/manifest?country=BR`. A resposta
pode ser:

- manifesto com `"country": "BR"`: é o recorte, e o catálogo na tela passa a
  ser o do Brasil;
- manifesto sem `country`: servidor anterior ao recorte, que ignora o
  parâmetro. O app aceita como catálogo completo e não repete o pedido;
- 404 com `"error": "country_not_available"`: o servidor recorta, mas não tem
  canais do país. O app pede o manifesto sem país uma vez e usa o catálogo
  completo. Qualquer outro 404 continua significando servidor sem v2;
- manifesto de outro país, ou com recorte que ninguém pediu: recusado, e o
  catálogo que estava na tela continua.

"Em uso" marca o catálogo que está de fato na tela (o escopo fica gravado no
snapshot, então vale também ao reabrir sem rede), não a escolha. Quando os
dois diferem, a opção escolhida aparece como "Escolhida" e uma linha fixa diz
qual catálogo está em uso e o motivo, se o app sabe: servidor que não separa
por país, país sem canais ou última atualização com falha. Escolher de novo a
mesma opção com outro catálogo na tela sincroniza outra vez. O andamento só
aparece na opção para a sincronização que a troca disparou.

Trocar a opção sincroniza de novo: o ETag guardado vale só para o escopo em
que foi gravado (o arquivo `catalog-v2-manifest.etag` passa a ter o escopo
pedido e o entregue), e os chunks do outro escopo saem na poda quando a
sincronização nova termina. Com o recorte na tela, a busca mostra "Buscar em
todos os países" logo abaixo da contagem de resultados (e abaixo do aviso de
nenhum resultado), com a linha "Muda a opção Catálogo para Todos os países.".
Durante a sincronização que ela dispara, o lugar mostra "Atualizando o
catálogo…" e não é clicável; o foco vai para o primeiro resultado ou, sem
resultado, para o teclado da TV (também ainda não conferido na caixa). O modo
standalone e as fontes embarcadas não têm escopo.

O cache usa leitura/escrita JSON em stream com substituição atômica, evitando
uma cópia integral em texto de catálogos grandes. O provisionamento privado do
Moto G7 foi validado via Tailscale HTTPS, com credenciais de catálogo e controle
no Keystore: 35.081 canais / 133 fontes e reprodução real pelo Cinema. Chaves de
integrações do backend não precisam ser copiadas para o Android. O teste opt-in
`ConnectedDeviceProvisionTest` recebe segredos por arquivo privado e comprova
autorização de controle sem disparar jobs. Protocolo e limites na revisão abaixo.

### Índice único do servidor (camada de dados)

O servidor tem um índice único de canais, que o Hub já usa. O app ganhou o
cliente dessas rotas (`catalog/ChannelIndexClient.kt`, CAT-02). Por enquanto
**"Favoritos", "Continue assistindo" e a tela de categoria usam o índice**
(ver abaixo); a tela inicial, "Todos os Canais", a busca e o player continuam
com o catálogo móvel
descrito acima, que o app ainda baixa inteiro. O cliente existe para a tela pedir uma página por vez, já
filtrada, em vez de manter o catálogo inteiro na memória (105 MB de heap na
caixa de 1 GB).

O que o app já faz com o índice é perguntar se o servidor o oferece e dizer a
resposta em "Dispositivo e servidor" (`catalog/IndexCatalog.kt`). A pergunta é
um pedido de `/api/categories`, feito à parte da sincronização: não a atrasa e
não muda o que a tela mostra, qualquer que seja a resposta. Ela acontece:

- quando o app conectado termina de sincronizar o catálogo, enquanto não há
  resposta, depois de uma falha passageira (sem rede, prazo, erro do servidor)
  e depois de "formato antigo": o servidor com índice responde assim enquanto
  regrava o índice do run, que chega minutos depois, no mesmo run;
- com o token recusado, só quando uma sincronização traz o catálogo do
  servidor, sinal de que o token foi liberado;
- depois de trocar o endereço ou o token, com a sincronização que a troca
  dispara (o que se sabia do servidor anterior é descartado, e durante a
  troca nenhuma pergunta sai);
- quando a pessoa aciona "Verificar o índice de canais" no painel.

Servidor que não tem a rota não é perguntado de novo até trocar de servidor ou
a pessoa pedir, e índice já encontrado também não. Sem servidor configurado
não há pergunta. Só uma pergunta roda por vez, e uma falha inesperada dela
vira "sem resposta", sem derrubar o app. O painel mostra uma destas frases, e
o botão fica sempre no lugar para o foco do controle remoto não se perder
quando a frase muda:

| Resposta                                   | Frase no painel                                                                                                                         |
| ------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------- |
| Pergunta em curso                          | "Verificando o índice de canais do servidor…"                                                                                           |
| O servidor tem o índice                    | "Índice de canais do servidor disponível · 12 categorias."                                                                              |
| O servidor (ou o gateway) não tem a rota   | "Este servidor não tem o índice de canais. O app usa o catálogo do aparelho."                                                           |
| Formato antigo (índice ainda não gravado)  | "O servidor ainda não montou o índice de canais. O app usa o catálogo do aparelho e verifica de novo na próxima atualização do catálogo." |
| Token recusado                             | "O servidor recusou o token deste aparelho ao consultar o índice de canais. Confira o token e verifique de novo pelo botão abaixo."      |
| Sem resposta agora                         | "O servidor não respondeu sobre o índice de canais. O app usa o catálogo do aparelho e verifica de novo na próxima atualização do catálogo." |

Cada pergunta concluída vai para o diagnóstico como
`catalog/channel_index_probed`, só com o gatilho e o desfecho (sem endereço,
token nem run). A que falha gera também `catalog/channel_index_failed`, do
cliente das rotas, com a rota, o tipo do erro e o **host** do servidor
(`endpoint_host`), como os eventos do catálogo móvel já fazem; nenhum dos dois
leva a URL inteira nem o token.

| Rota                       | O que o cliente lê                                                        |
| -------------------------- | ------------------------------------------------------------------------- |
| `GET /api/categories`      | Abas com contagem; é também a sonda de capacidade                         |
| `GET /api/channel-groups`  | Página de cards (`offset`, `limit`), com `facets` só na primeira página   |
| `GET /api/category-brands` | Modalidades e emissoras dos filtros atuais, com as facetas                |
| `GET /api/channel-groups/lookup` | Cards por chave do card ou por id de fonte (`keys=a,b`)             |

A URL-base salva vale como está, com ou sem o prefixo `/catalog` do gateway, e
o token do aparelho vai em `Authorization: Bearer`, como no catálogo móvel.
Pelo gateway as três rotas exigem esse token; na LAN o servidor não o confere.
Endereço com `usuario:senha@`, `?` ou `#` é recusado, e redirecionamento (3xx)
não é seguido: a resposta tem de vir do servidor salvo e o token não sai dele.

Os filtros são um valor (`IndexFilters`) com os nomes de parâmetro do servidor:
`category`, `genre`, `country`, `quality`, `format`, `health`, `adult`, `sport`,
`brand`, `q` e `sort`. Os padrões são os do Hub e vão sempre no pedido:
`health=working` ("Funcionando") e `adult=0` ("Livre"). País vazio, o valor
que a faceta `country` devolve para "sem país", vai como `__UNKNOWN__`. Valor
com vírgula (o separador das listas) não é enviado: o pedido volta com erro de
filtro inválido em vez de aplicar outro filtro. `/api/category-brands` não
recebe `brand`, `sport` nem `sort`, que o servidor ignora nessa rota. O mesmo
filtro gera sempre a mesma URL, então o `ETag` que a rota devolve pode voltar
em `If-None-Match`; o 304 chega como "não modificado" e quem chama mantém o que
já tinha. ETag que não cabe num cabeçalho é descartado. O cliente não guarda
página nem ETag em disco.

Cada resposta é lida em stream, com teto de bytes já descomprimidos (256 KiB
nas abas, 1 MiB nas emissoras, 2 MiB numa página), prazo de conexão e leitura
iguais aos do catálogo móvel e teto total de 30 s por pedido. Uma página tem
no máximo 100 cards. O teto da página e o tamanho máximo são provisórios: o
tamanho real de uma página e o custo dela na caixa de 1 GB ainda não foram
medidos. Cancelar a corrotina fecha o socket. Os erros são tipados e nenhuma
exceção sai do cliente além do cancelamento: sem servidor configurado, sem
rede, falha de TLS, prazo estourado, credencial recusada (401/403), servidor
sem índice, filtro inválido, corpo inválido, corpo grande demais, outro status
HTTP e run trocado no meio da paginação.

`lookup` é o que favoritos e "Continue assistindo" usam no lugar da passada
pelo catálogo inteiro, quando o servidor tem o índice. A chave do card é a mesma do catálogo
móvel (`ChannelGrouping.cardKey`, com o prefixo das rádios dos dois lados) e o
id de fonte é o mesmo cálculo sobre a URL (`ChannelGrouping.channelId`), então
o item do histórico é procurado pelo id da fonte que tocou e, sem ela, pela
chave do título. O cliente manda lotes de 100 chaves (o servidor aceita 500
por pedido), devolve só as chaves achadas e traz as fontes funcionando do card,
como a grade (todas, quando nenhuma funciona). Gateway anterior a essa rota responde 404 só nela.

Com o índice disponível, `catalog/IndexLibrary.kt` pede os cards do histórico
e dos favoritos (id da fonte guardada e chave do título de cada um) e os
guarda só em memória:

- "Continue assistindo" segue as mesmas regras de antes (um card por canal, a
  fonte que tocou na frente, edição estrangeira não vira o card local pelo
  nome), sobre os cards devolvidos em vez do catálogo inteiro.
- "Favoritos" mostra o card atual do canal (nome, logo, fontes funcionando) e
  **um card por canal** quando várias fontes do mesmo canal estão favoritadas.
  Sem índice continua um card por fonte guardada. Quando o índice só acha o
  canal pelo nome (não conhece a fonte guardada), a fonte que a pessoa
  favoritou continua no card, depois das fontes do servidor: "Assistir" abre
  uma fonte funcionando, e a guardada segue na lista de fontes.
- O coração do card (na fileira, na ficha e em "Continue assistindo") está
  cheio quando algum favorito é do canal: os de id igual ao de uma fonte do
  card e os que a fileira de favoritos resolveu para ele, mesmo que a fonte
  guardada tenha parado e não esteja mais no card. O toque no coração cheio
  tira todos esses favoritos de uma vez, sem desfazer; no vazio, grava a fonte
  principal.
- Enquanto a resposta não chega, para o canal que acabou de tocar e sempre que
  o pedido falha, a tela mostra o que mostrava antes: catálogo do aparelho em
  "Continue assistindo", cópia guardada em "Favoritos". Canal que saiu do
  índice continua na lista com a cópia guardada. Não há estado de carregamento.
- A chave de cada cartão nas duas fileiras é o id do item guardado, igual antes
  e depois de o card do servidor entrar, para o foco do controle não se perder.

O primeiro pedido sai assim que a sonda acha o índice. Canal novo no histórico
ou favorito novo é pedido 1,5 s depois da última mudança, e só as chaves que
faltam. Run novo do catálogo pede tudo de novo na hora, e a resposta anterior
fica na tela até a nova chegar; resposta de outro run no meio (`RunChanged`)
faz o mesmo, uma vez. Falha
passageira mantém o que já havia e o pedido volta na próxima mudança ou
sincronização. Token recusado ou servidor de volta ao formato antigo rebaixam
o estado do índice, e o painel de conexões passa a dizer isso. 404 só nessa
rota (gateway antigo) desliga só essa busca, até trocar de servidor ou a
pessoa acionar "Verificar o índice de canais": o índice continua disponível. Cada pedido vai para o diagnóstico como
`catalog/channel_index_lookup`, com contagens (chaves pedidas, cards achados,
lotes, milissegundos) e o desfecho, sem chave nem nome de canal; a falha gera
também o `channel_index_failed` do cliente, com o host.

O pedido leva o país do recorte em uso (`country`), com a regra do filtro de
país da grade: o canal com edição do país vem com ela na frente, como
principal, e o que não tem vem igual. A regra **não tira** as fontes dos
outros países; por isso o card do índice pode ter mais fontes que o do
catálogo móvel recortado, que só leva as do país e as sem país. Trocar o
recorte refaz a busca.

**Tela de categoria em páginas** (`catalog/IndexCategoryPager.kt`). Com o
índice disponível, abrir uma categoria pede a primeira página de
`/api/channel-groups` (40 cards) com os padrões "Funcionando" e "Livre" e o
país do recorte. Só as abas que o índice anunciou na sonda abrem assim: para
um slug que ele não conhece o servidor devolveria todos os canais. "Em
Destaque" e "Todos os Canais" continuam com o catálogo do aparelho.

- A tela é uma grade só (duas colunas no celular em pé), na ordem do servidor. As
  opções de país, qualidade, formato, saúde e classificação ficam na faixa
  abaixo das categorias. Emissora e modalidade aparecem quando há opções.
  Escolha com toque ou OK e use Voltar para cancelar. Cada filtro aceita
  uma opção por vez. "Tudo" remove a restrição daquela dimensão e "Sem país"
  busca só edições sem país informado. "Restaurar padrões" retoma o país do
  catálogo, Funcionando e Livre. A seleção vale só para a categoria aberta.
- As contagens vêm da primeira página, sem recalcular sobre os cards visíveis.
  Mudar um filtro cancela a consulta anterior e começa no primeiro card.
  Se a consulta falhar, use "Tentar novamente".
- Enquanto busca a primeira página com os padrões, a grade mostra os cards
  locais. Com filtros personalizados, espera a resposta para evitar exibir
  canais fora da seleção. As páginas seguintes têm marcadores sem foco no fim.
- A página seguinte é pedida quando a tela chega a 20 cards do fim do que já
  carregou, uma por vez.
- Memória: até 800 cards da categoria aberta (depois disso a lista para e um
  aviso manda usar a busca) e os da categoria aberta antes dela. Valor
  provisório, a medir na caixa.
- Outro run no meio recomeça da primeira página, uma vez, com a lista antiga
  na tela até a nova chegar. Falha passageira mantém o que carregou, mostra um
  aviso e tenta de novo ao rolar (depois de 5 s) ou na próxima sincronização.
  Token recusado, rota ausente ou formato antigo rebaixam o índice e a tela
  volta ao catálogo do aparelho, com as seções.
- O coração segue a regra de todos os favoritos do canal. No player, os relacionados e
  a troca de canal seguem os cards carregados na categoria quando ela contém
  o canal atual. Aproximar-se do fim também pede mais uma página. Fora dessa
  lista, vale o catálogo local. A ficha e a lista de fontes da TV mostram a
  saúde informada pelo índice. O código da edição continua legível em ROMs
  sem o glifo da bandeira.
- Cada página vai para o diagnóstico como `catalog/channel_index_page`: a aba,
  o offset, os cards recebidos, o total, os cards em memória, os milissegundos
  e o desfecho, sem nome de canal.

**Critério de capacidade** (`indexCapability`, função pura sobre a resposta de
`/api/categories`):

| Resposta da sonda                                           | Decisão                                           |
| ------------------------------------------------------------ | ------------------------------------------------- |
| 200 com `source == "channel_index"`                          | O índice atende                                   |
| 404, 406 ou 501 (gateway ou servidor sem a rota)             | Catálogo móvel; não sondar de novo nesse servidor |
| 200 no formato antigo, sem `source`                          | Catálogo móvel agora; nova sonda depois           |
| 401 ou 403                                                   | Erro de credencial, sem fallback                  |
| Sem rede, TLS, prazo, 3xx, 5xx, corpo inválido ou grande demais | Catálogo móvel agora; nova sonda depois        |

Servidor sem índice responde 200 nessas rotas pelo handler antigo, em outro
formato: por isso o critério é o campo `source`, não o status. O formato
antigo não é definitivo porque o servidor com índice também responde assim na
janela entre publicar um run e regravar o índice dele; o erro leva o `run_id`
da resposta antiga, para a sonda ser refeita quando o run mudar. A vitrine
`destaque` do índice traz `source` como as outras páginas, mas é fixa e sem
facetas: a sonda continua sendo `/api/categories`.

Os cards da rota viram o mesmo `ChannelGroup` do catálogo móvel, com a chave
do servidor e as variantes na ordem dele: funcionando primeiro, depois a
edição e a qualidade; com filtro de país, as edições pedidas vêm antes das
outras, mesmo as que falharam. Fonte sem URL sai antes de o card ser montado,
e card sem nenhuma fonte tocável é descartado. Saúde, formato e motivo da
falha de cada fonte, que o `ChannelVariant` não guarda, ficam ao lado em
`IndexCard.sources` e são achados pelo id da fonte (`IndexCard.source`), não
pela posição: a tela reordena e tira fontes de URL repetida. Os testes do
parser leem respostas gravadas do servidor para um índice sintético
(`app/src/test/resources/channel-index/`), que
`tests/test_android_index_fixtures.py` mantém iguais ao que as rotas respondem.

### Segurança de rede

Em LAN, o backend aceita apenas clientes de ranges privados, loopback,
link-local e Tailscale, e endpoints mutáveis exigem token. A produção operacional
é o Docker local; a política do gateway efetivamente usado determina quais rotas
estão acessíveis remotamente. O app não tem token de controle nem envia
operações. HTTP simples é aceito porque parte das fontes IPTV ainda
não oferece HTTPS.

### Tela inicial e ficha do canal

"Continue assistindo" mostra um card por canal, do mais recente para o mais
antigo, com o nome e o logo do card do catálogo. O histórico guarda a fonte
que tocou (o formato gravado não mudou); a cada mudança do histórico ou do
catálogo o app procura o card de cada item, pela URL da fonte e, quando a URL
saiu do catálogo, pelo nome do canal. Tocar o card abre a ficha, e "Assistir
agora" toca primeiro a fonte assistida por último, seguindo pelas outras do
card; o selo de qualidade do card é o dessa fonte. O coração do card fica
cheio quando qualquer fonte dele é favorita.

Continuam na fileira como estão, com o título da fonte e tocando a URL
guardada: o canal que não está no catálogo em uso, a edição de outro país
quando o catálogo é só o do Brasil ("ESPN CO" não vira o ESPN brasileiro) e
os filmes, episódios e títulos de addon. Ao abrir o app, a fileira pode
mostrar os itens crus por um instante, até a primeira busca terminar.

O número "N fontes" do card, do destaque, da busca, da ficha e do player sai
da mesma conta: uma fonte por URL tocável. Com mais de uma, a ficha lista as
fontes, uma por linha, com a sigla do país da edição (quando há), a qualidade
e "Fonte N"; cada linha toca a própria fonte, pelo toque ou pelo D-pad, e a
fonte denunciada aparece marcada como "Denunciada" e segue tocável. Com uma
fonte só, não há lista. Com a tela deitada no celular, a ficha rola. Na TV, a
opção de fonte nos ajustes do player lista as mesmas linhas; no celular o
player segue com a escolha por edição e qualidade.

Na TV, o cabeçalho mostra só a marca e as ações, e o card sem logo usa uma
placa neutra do tema com iniciais discretas. No celular o cabeçalho segue com
a contagem e a idade do catálogo e a placa segue com a cor de marca. Nos dois,
"Conexões" mostra a linha "N canais · N fontes · idade" abaixo do estado do
catálogo.

### Navegação e conexão com a máquina

No celular, a barra inferior leva às cinco seções: Início, Ao vivo, Cinema,
Minha lista (favoritos e assistidos recentemente) e Buscar. No tablet, as
mesmas seções ficam num trilho lateral. Cada seção guarda a rolagem; tocar na
seção aberta volta ao topo, e o voltar leva a Início antes de sair do app. A
barra some no player, nas fichas, em Configurações e com o teclado aberto.

A engrenagem abre Configurações, que reúne servidor, escopo do catálogo,
atualização das fontes, Addons, Estatísticas e diagnóstico. Nenhuma delas
aparece na navegação principal. Configure ali a URL-base da máquina (LAN ou Tailscale) e o token de
aparelho; "Testar conexão" pede o manifesto do catálogo v3 (ou o v2, em servidor antigo) com esse token e diz
se o servidor liberou ou recusou o aparelho.
Cinema oferece busca, rolagem contínua, filmes, séries, temporadas/episódios e
programas gravados no player nativo, com pôster e sinopse do TMDB; o mesmo
filme vindo de várias fontes aparece uma vez, com todas elas no player: se uma
falha, entra a próxima no ponto em que o filme estava, e `MENU` (na TV) ou a
lista de fontes (no celular) troca à mão. Quando o servidor tem addons
instalados (no Hub, em Configurações → Addons), o Cinema ganha a aba
**Addons**: a grade junta as fileiras dos addons, a busca consulta todos, e
"Assistir" pede os streams ao servidor e toca o melhor, com os demais como
fontes do mesmo título no player (`MENU` troca; se um falha, entra o
próximo). O botão de legendas do player liga a legenda que o addon traz, em
português quando houver.

Com servidor, o celular e a TV também abrem fontes debrid e NZB e as
bibliotecas Jellyfin, Emby, Plex e WebDAV. “Em cache” indica confirmação
da conta. Durante a preparação, “Cancelar” fecha o pedido. AceStream exige
confirmação do aviso de P2P a cada abertura e fica fora da troca automática.
Ao retomar, o app pede uma fonte atual e usa o ponto salvo pelo título.

Série de addon abre temporadas e episódios como as do catálogo. Em
Configurações fica a tela **Addons**, com os addons do servidor e a saúde de
cada um. Com o escopo `addons` no token do aparelho, ela também instala por
URL (no celular), habilita, desabilita e remove; sem ele, só lista. Ver
[Addons](../integrations/addons.md). Estatísticas mostra, só para
leitura, o último run, o histórico, a duração das etapas e a saúde das fontes
(`/api/stats`). O app não dispara operações do pipeline: isso fica no Hub, na
CLI e no bot. Pelo gateway, Cinema e Estatísticas usam o mesmo bearer do
catálogo (ver `docs/operations/docker-local.md`). Atalhos ao Hub no navegador
continuam disponíveis sem tokens; a política do gateway determina o acesso.
URL salva, catálogo e resposta HTTP não comprovam saúde de containers. No
Android 17, conceda a permissão LAN solicitada para servidores locais.

A indicação de VPN vem do Android e não confirma login no Tailscale. Google Cast
exige Play Services e receptor compatível que consiga alcançar a URL do vídeo;
a VPN do telefone não é compartilhada com a televisão. Não há suporte universal
DLNA/Miracast ou espelhamento nesta implementação.

Escopo das correções, pendências e aceitação física em
[Revisão do Android](android-review.md). Controle remoto (D-pad), Android 7.x
e caixas de TV com 1 GB têm plano próprio em
[Android 7+ e Android TV](android-tv-plan.md).

## Android TV

Na TV o app abre em modo de controle remoto: o foco anda pelo D-pad, com
contorno no item focado, e nada depende de toque. Ele entra pelo launcher
Leanback e roda a partir do Android 7.0, inclusive em caixas de 1 GB. As
capturas abaixo vêm de uma caixa de 1 GB com Android 7.1, ligada a um servidor
de demonstração: canais, filmes e programação são inventados.

<p align="center">
  <img src="../assets/screenshots/android-tv-inicio.png" alt="Tela inicial do app na TV, com o menu lateral, os favoritos e os canais assistidos recentemente" width="48%" />
  <img src="../assets/screenshots/android-tv-busca.png" alt="Busca na TV com os canais encontrados e o resultado focado pelo controle remoto" width="48%" />
</p>
<p align="center">
  <img src="../assets/screenshots/android-tv-guia.png" alt="Ficha do canal na TV, com o programa de agora, a barra de progresso, o próximo programa e as fontes" width="48%" />
  <img src="../assets/screenshots/android-tv-cinema.png" alt="Cinema na TV, com os pôsteres dos filmes, as abas de séries e programas e a ordem por destaques ou de A a Z" width="48%" />
</p>

| Tecla | No player |
| --- | --- |
| OK | mostra os controles |
| Esquerda / direita | busca, quando o conteúdo permite |
| Cima / baixo, `CH+` / `CH-`, próxima / anterior | troca de canal |
| Play/pause, play, pause, avançar, retroceder | o que o nome diz |
| `MENU` | ajustes: fonte, áudio e legenda |
| `INFO` | painel do canal |
| Voltar | fecha o painel, depois os controles, depois o player |

- **Painel do canal:** categoria, qualidade, fonte em uso, posição na lista
  e o programa de agora e o seguinte. Some sozinho em 8 s. O guia vem do
  servidor (`/catalog/api/guide`, com o bearer do aparelho); sem servidor ou
  sem guia para o canal, o painel mostra só a identificação.
- **Busca:** o catálogo e o Cinema usam um teclado do próprio app. Em caixas
  sem teclado Leanback, o teclado de toque do sistema não se opera pelo D-pad.
- **`GUIDE`:** o app também a aceita, mas em várias ROMs de TV ela é tecla
  global do sistema e nunca chega ao app. Na caixa de teste só `INFO` abre o
  painel.
- **Aparelhos fracos:** fundos com desfoque e o brilho animado dos
  carregamentos são trocados por versões estáticas.

O endereço e o token do servidor ainda são digitados no campo de texto do
sistema; em caixa sem teclado Leanback, use um teclado USB ou o `adb`.
Histórico das decisões em [Android 7+ e Android TV](android-tv-plan.md).

### Android 7.0 ou mais novo

O mesmo APK atende celular, tablet e TV a partir do Android 7.0 (API 24). O que
muda nas versões antigas:

| Recurso | Android 7.x | Alternativa |
| --- | --- | --- |
| Picture-in-Picture | Não existe antes da API 26; o botão não aparece | — |
| Google Cast | Só com Google Play Services; caixa sem GMS não transmite nem recebe | Use o app direto na TV |
| Tailscale oficial | O app atual exige Android 8.0 | Endereço da LAN ou o `tailscaled` oficial para Linux (ARM) como daemon, em aparelho com root; ver [Android 7+ e Android TV](android-tv-plan.md) |

Sem servidor, o app monta o catálogo no próprio aparelho e não depende de
nenhum dos três.

## Stack

- Kotlin, Jetpack Compose e Material 3.
- Media3/ExoPlayer para HLS, MPEG-TS, DASH sem DRM e progressivo.
- OkHttp, kotlinx.serialization e Coil.
- Adaptive icons, ícone monocromático Android 13+, TV banner e PiP. O
  pipeline completo de ícones — SVG mestre, conversão, safe zone e
  estrutura de mipmaps — está documentado em
  [Ícones e identidade visual](../reference/icons.md).

## Player

O overlay segue o app do YouTube, com as cores do StreamWorks:

- um toque mostra ou oculta os controles, que somem sozinhos após 3 s de
  reprodução; dois toques nas metades buscam ±10 s quando há janela de busca;
- topo: fechar (seta para baixo), Cast, legendas (CC) e engrenagem, que abre a
  folha com fonte, faixa de áudio e "reportar fonte ruim";
- centro: play/pause (o spinner ocupa o lugar durante o carregamento) e ±10 s;
- base: "AO VIVO" (vermelho na borda do live; toque volta à borda) ou tempo do
  VOD, PiP e girar a tela; a barra de busca só aparece em VOD ou live com
  janela de pelo menos 2 min;
- brilho à esquerda e volume à direita são sliders verticais como no app da
  Netflix, visíveis só com os controles: o resto da tela não captura arrasto.

Não há botão de tela cheia: em paisagem o vídeo ocupa a tela toda, imersivo.
"Girar" força a orientação oposta e devolve o controle ao sensor quando o
aparelho chega fisicamente nela; Back em paisagem volta para retrato. Telas e
controles usam `safeAreaPadding()` (barras + recorte da câmera), porque
`systemBarsPadding` deixava o notch cobrir o começo dos títulos em paisagem.

A marca no app é o mesmo bitmap do `BrandMark` do Hub
(`res/drawable-nodpi/brand_mark.webp`), e o ícone adaptativo redesenha o logo a
partir de `assets/streamworks-android-fg.svg`.

## Build e teste

```bash
cd apps/android
./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon
```

Use JDK 26 ou superior (validação local com JDK 27); o source/target Java do
projeto é 26. Target SDK 37, minSdk 24 (Android 7.0). O bytecode Java 26 vira
dex compatível com a API 24 no D8; o que o 7.x não tem são APIs da biblioteca
(`java.time`, `List.of` etc.), e o lint `NewApi` reprova o uso delas. PiP só
existe a partir da API 26 e é desligado abaixo disso. O aparelho não roda JDK:
a tabela "Qual Java roda no aparelho" em [Android 7+ e Android TV](android-tv-plan.md)
separa JDK de build, nível de bytecode e biblioteca Java de cada versão do
Android. Direção visual e metas de desempenho do app em
[Design do app Android](android-design.md).

APK: `apps/android/app/build/outputs/apk/debug/app-debug.apk`.

Aparelhos de teste: Moto G7 (celular) e caixa MXQ Pro 4K 5G (TV), por ADB
USB, depois rede, e só então emulador, um por vez. Procedimento completo,
inclusive o painel de aparelhos do T3 Code, na skill
[`streamworks-android-devices`](../../.agents/skills/streamworks-android-devices/SKILL.md);
`tools/android_device.sh status` mostra o que responde agora.

Com dados pessoais, prefira instalação `adb install -r` dos dois APKs e
`am instrument` direto. Uma rodada de `connectedDebugAndroidTest` desinstalou o
app no teardown e apagou dados locais. Incidente e protocolo seguro em
[Revisão do Android](android-review.md).

Instalação no dispositivo conectado:

```bash
adb install -r apps/android/app/build/outputs/apk/debug/app-debug.apk
adb shell am force-stop com.streamworks.android.debug
adb shell monkey -p com.streamworks.android.debug 1
```

O debug usa o pacote `com.streamworks.android.debug` (nome "StreamWorks
Dev") e convive com o release (`com.streamworks.android`) no mesmo aparelho.
Cada um tem os próprios dados e o próprio token de aparelho. O APK de testes
instrumentados é `com.streamworks.android.debug.test`.

### Testes de tela na JVM

As telas têm um teste só, em `app/src/sharedTest/java`, que roda em dois
lugares: na JVM com Robolectric (`testDebugUnitTest`, em todo PR) e no emulador
ou aparelho (`androidTest`). Teste novo de tela entra ali, e só vai para
`src/androidTest` quando depende do aparelho: decodificador de vídeo, foco entre
janelas, Keystore de hardware, PiP.

Na JVM, o que muda para quem escreve o teste:

- A fila principal e o relógio só andam quando o teste pede. Use `awaitMain`
  (ViewModel e player) ou `waitForApp` (tela) em vez de `Thread.sleep`.
- `pressKey` entrega a tecla do controle direto à janela.
- O Robolectric não tem `AndroidKeyStore`; `RobolectricApplication` põe um cofre
  em memória no lugar e apaga o endereço de servidor que o build local embute.
- Teste de `CatalogViewModel` passa as próprias fontes ou um servidor local
  (`MockWebServer`). Sem isso, o modo sem servidor baixaria as listas reais.
- A cobertura do JaCoCo só conta essas classes por causa do
  `isIncludeNoLocationClasses` no `build.gradle.kts`.

### Smoke de foco no Android TV API 24

O CI usa a classe `TvFocusTest`, com catálogo sintético e navegação por
D-pad. Para reproduzir em Linux com KVM, SDK no PATH e JDK do projeto,
reserve o emulador e deixe o ADB sem aparelhos conectados. O script recria
o AVD `streamworks-ci` e pode reiniciar o servidor ADB se o boot falhar.
Compile antes de abrir o AVD. O exemplo usa um diretório temporário para
preservar os AVDs pessoais.

```bash
(
  set -euo pipefail
  image='system-images;android-24;android-tv;x86'
  sdkmanager emulator "$image"
  (cd apps/android && ./gradlew assembleDebug assembleDebugAndroidTest --no-daemon)
  ANDROID_AVD_HOME=$(mktemp -d)
  export ANDROID_AVD_HOME
  trap 'rm -rf -- "$ANDROID_AVD_HOME"' EXIT
  tools/ci/android_emulator_boot.sh emulator.log "$image"
  trap 'adb emu kill || true; rm -rf -- "$ANDROID_AVD_HOME"' EXIT
  adb install -r -t apps/android/app/build/outputs/apk/debug/app-debug.apk
  adb install -r -t apps/android/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
  adb shell am instrument -w -e class com.streamworks.android.TvFocusTest \
    com.streamworks.android.debug.test/androidx.test.runner.AndroidJUnitRunner | tee instrumentation.log
  grep -Eq '^OK \([1-9][0-9]* tests?\)$' instrumentation.log
)
```

O resultado precisa mostrar pelo menos um teste aprovado. O comando
`am instrument` pode devolver zero mesmo se o processo do teste cair.

### Emulador local

O SDK fica em `~/Android/Sdk` (ou `$ANDROID_HOME`), fora do git.
`tools/android_emulator.sh` reinstala o que faltar e sobe a AVD
`streamworks-api37` (API 37, `google_apis`, x86_64, exige `/dev/kvm`):

```bash
tools/android_emulator.sh setup   # cmdline-tools (sha1 conferido), emulator, image, AVD
tools/android_emulator.sh start   # HEADLESS=1 para rodar sem janela
export ANDROID_SERIAL=emulator-5554
tools/android_emulator.sh stop
```

Com um aparelho USB conectado, `adb` sem `-s`/`ANDROID_SERIAL` não sabe qual
usar. A imagem `google_apis` traz Google Play Services, então o emulador
exercita o botão e o seletor de Cast, que não aparecem no Moto G7 (LineageOS sem
GMS). O emulador usa NAT próprio e não enxerga receptores Cast da LAN por mDNS:
ele valida a UI do Cast; transmitir de fato exige aparelho com GMS na mesma rede.
O decoder `c2.goldfish.h264.decoder` falhou no meio de lives H.264 reais
(2026-10-15), mesmo com `-gpu host`; o player prefere o decoder de software e o
emulador toca os lives, mas medições de desempenho continuam no aparelho físico.
O `start` desliga o aviso de primeira vez da tela imersiva e as notificações
flutuantes, que cobriam o player e roubavam toques dos testes.

Para usar o catálogo real no emulador, provisione-o como em
[Revisão do Android](android-review.md): `ConnectedDeviceProvisionTest` com o
JSON enviado por stdin para `cache/device-provision.json`.
O `espresso-core` 3.7.0 é fixado no `androidTest` porque o 3.5 trazido pelo
`ui-test-junit4` chama `InputManager.getInstance`, removido na API 37.

### Roteiro de fluxos no emulador (2026-12-27)

Emulador de celular com API 37, app 1.27.1 de debug. O catálogo v2, a origem ao
vivo contínua e um filme de 10 minutos eram sintéticos e ficavam na própria
máquina. Os passos são os do [roteiro de fluxos](device-flows.md).

| Verificação | Observado |
| --- | --- |
| Abrir o app | A tela inicial aparece com conteúdo, sem erro |
| Canal ao vivo | Toca em até 7 s |
| Girar com o canal ou o filme tocando | O vídeo continua e vai à tela cheia; em pé, volta ao tamanho normal |
| Sair para a tela inicial do aparelho | Abre o Picture-in-Picture; ao voltar, o player está tocando |
| 14 s sem rede no ao vivo | Mostra "Reconectando ao vivo…" e volta cerca de 4 s depois da rede |
| Fechar o app no meio do filme | "Continuar assistindo" mostra o progresso, e o filme retoma em 5:04 |
| Apagar e acender a tela durante o filme | O áudio segue, e a imagem volta |
| 29 s sem rede no filme | Não para: o que já estava baixado cobre a queda |
| Voltar com o player aberto | Fecha o player e mostra a ficha |
| Abrir uma categoria de 60 canais | Grade de duas colunas; rola até o último, e voltar da ficha mantém a posição |
| Buscar "noticias", sem acento, com o teclado na tela | Acha os 30 canais; abrir um deles recolhe o teclado |

As duas últimas linhas já são com as correções que o próprio roteiro motivou: a
categoria era uma fileira só, e o teclado cobria metade da ficha. Com a lista no
fim, voltar da ficha a desloca um pouco, porque a barra inferior some e volta.

Uma vez, com o emulador recém-ligado, o app abriu com a tela preta e voltou ao
normal ao sair e entrar. Em 12 aberturas a frio seguidas não se repetiu; em
aparelho físico não foi conferido.

Falta o controle remoto do Hub. O emulador não prova fluidez nem consumo.

### Soak de canais live

`LiveSoakTest` toca canais reais em sequência e registra primeiro frame,
segundos travados, caminho final (`hls`/`ts`) e erros recuperados no logcat
(tag `LiveSoak`, sem URL). Só roda com `liveChannels` (JSON
`[{"title","url"}]` em Base64), portanto não depende de rede no CI:

```bash
adb shell am instrument -w -e class com.streamworks.android.LiveSoakTest \
  -e soakSeconds 90 -e liveChannels "$(base64 -w0 canais.json)" \
  com.streamworks.android.debug.test/androidx.test.runner.AndroidJUnitRunner
adb logcat -d -s LiveSoak:I
```

O aparelho usa o DNS da própria rede: domínios que só o resolvedor do stack
conhece (ex.: `ennai.top`) falham com `IO_NETWORK` no celular e tocam no
desktop.

## Release

O keystore nunca é versionado. Configure fora do repositório:

```properties
# ~/.gradle/gradle.properties
STREAMWORKS_STORE_PASSWORD=...
STREAMWORKS_KEY_ALIAS=streamworks
STREAMWORKS_KEY_PASSWORD=...
```

Coloque o keystore em `apps/android/streamworks-release.jks` e execute:

```bash
cd apps/android
./gradlew assembleRelease bundleRelease --no-daemon
```

As tags `vX.Y.Z` também geram APK/AAB assinados no GitHub Actions, com os
secrets do ambiente `release` ([CI/CD e releases](../ci-cd-release.md#secrets)).

## Estrutura

```text
apps/android/app/src/main/
  assets/                    fontes, filtros e perfis embarcados
  java/com/streamworks/android/
    catalog/                 fetch, parsing, cache e agrupamento
    data/                    preferências, crash e diagnóstico
    player/                  Media3, PiP e playback
    ui/                      Compose, busca e navegação
  res/                       adaptive icons, banner, fontes e shortcuts
```

O backup automático fica desabilitado para não exportar URLs, favoritos ou
histórico.

## Consumo de recursos

O comportamento é coberto pelo checklist físico; o consumo é medido por
`tools/ci/android_resource_probe.sh`, que amostra PSS a cada 10 s, soma o
tráfego do UID do app e lê os mAh estimados de `batterystats`:

```bash
tools/ci/android_resource_probe.sh 300 android_resource_probe.json
```

A saída é um JSON com esquema versionado, sem URL, token ou conteúdo do
usuário. Cada linha cobre a primeira sincronização, que é o pior caso de
memória e rede:

| Métrica         | Moto G7, SDK 35 | Emulador API 34 |
| --------------- | --------------- | --------------- |
| PSS pico        | 293 MiB         | 274 MiB         |
| PSS médio       | 169 MiB         | 207 MiB         |
| Rede na 1ª sync | 2,7 MiB         | 2,4 MiB         |
| Bateria         | 29,4 mAh em 300 s | nula — sem significado em emulador |

Medido com a build 1.2.1 em 2026-08-04. Os 29,4 mAh equivalem a ~353 mA de
dreno médio, ou cerca de 8 h contínuas na bateria de 3000 mAh do aparelho.

Com o cabo USB ligado o framework se considera em carga e zera o drain, então
o script emite `dumpsys battery unplug` antes de medir e `battery reset` no
`trap` de saída. O campo `battery_unplugged` do JSON registra se isso
funcionou; quando é `false`, o valor de bateria não vale nada.

## Downgrade

Voltar para um APK anterior preservando dados exige a flag `-d`:

```bash
adb install -r -d StreamWorks-Android-<versão-anterior>.apk
adb shell am start -W -n com.streamworks.android/.MainActivity
```

Ensaiado em 2026-08-04 de 1.2.1 para 1.2.0: instalação aceita, dados
preservados e `MainActivity` retomada em 1,3 s. Se o downgrade for recusado, a
alternativa é desinstalar e reinstalar — o que apaga favoritos, histórico e
cache do catálogo. O procedimento completo de rollback está em
[Catálogo e snapshots](../operations/catalog.md).
