# Servidores remotos: Jellyfin, Emby, Plex e WebDAV

Estado: **implementado no servidor e no Hub** (ADD-10). Android e SMB ficam de
fora. O guia de uso está em
[integrations/addons.md](../integrations/addons.md#seu-servidor-jellyfin-emby-plex-ou-webdav).

## Desenho

O servidor do usuário é um **addon interno**, como as listas: o registro guarda
a base `internal://servidor/<chave>/<geração>` e `RemoteServers.wrap` atende essas URLs no
protocolo de addons. O agregador, as fileiras do Cinema, a busca e a pausa por
falhas funcionam sem saber a diferença.

| Módulo | Papel |
| --- | --- |
| `src/remote_media.py` | contrato: biblioteca, título, episódio, fonte, reprodução e `Connector` |
| `src/remote_jellyfin.py`, `remote_plex.py`, `remote_webdav.py` | um conector por serviço |
| `src/remote_http.py` | pedidos com as defesas de `addon_fetch`, mais `POST`, `PROPFIND` e fluxo |
| `src/remote_servers.py` | banco, protocolo, bilhetes, proxy, progresso e rotas |

O conector devolve **caminhos relativos à base do servidor**, sem credencial.
Um serviço novo implementa `Connector` e entra em `RemoteServers._connector`.

| | Jellyfin / Emby | Plex | WebDAV |
| --- | --- | --- | --- |
| Login | usuário e senha, ou chave de API | código em `plex.tv/link` | usuário e senha, token ou aberto |
| O que fica guardado | token (a senha é descartada) ou a chave | token do servidor escolhido, não o da conta | a senha ou o token |
| Catálogo | direto do servidor, 100 por página | idem | índice local, relido a cada 12 h |
| Conversão | `PlaybackInfo` com o perfil do navegador | `transcode/universal` | não há |
| Progresso | `Sessions/Playing*`; por chave, `UserData` | `/:/timeline` e `/:/scrobble` | não há |
| Ao remover | `Sessions/Logout` | nada: revogue em Aparelhos Autorizados | nada |

Decisões que saíram de testes com os servidores reais:

- **Um `DeviceId` por login.** O Jellyfin derruba o token anterior do mesmo
  aparelho, e o Emby devolve o mesmo token. Com um id fixo, testar um servidor
  já conectado encerraria a sessão em uso.
- **Chave de API não tem usuário.** `Sessions/Playing` responde 204 e não grava.
  A posição vai em `UserItems/{id}/UserData` (Jellyfin) ou
  `Users/{id}/Items/{id}/UserData` (Emby). Com mais de um usuário, o nome é
  obrigatório.
- **Item apagado não é falha.** Ficha vazia e lista de fontes vazia, sem contar
  para a pausa do addon.

## Reprodução

Quem converte é o servidor de origem. A ficha traz uma ou duas fontes:

- arquivo que o navegador toca (MP4 com H.264, WebM): só **Original**;
- o resto: **Convertido pelo servidor** (HLS com H.264 e AAC), que vem primeiro,
  e **Original**, com `web_ready: false`, para o cliente que o decodifica.

O endereço é `/api/addons/remote/<bilhete>/<nome>`, do próprio Control Room. O
`/hls-proxy` não serve: ele leva a URL da origem na consulta, e com ela o token.

- **Bilhete:** `<chave>.<validade>.<conteúdo>.<assinatura>`. O conteúdo é o
  caminho no servidor e o que o progresso precisa. A assinatura é HMAC-SHA256
  com uma chave por servidor, que só existe no banco: reiniciar não invalida.
  Remover o servidor ou **trocar a credencial** invalida todos, também os de
  capa e legenda, que não vencem: a chave troca na mesma transação da
  credencial. Capa salva nos favoritos antes da troca deixa de abrir.
- **O conteúdo é legível.** Ele é comprimido e assinado, não cifrado. Por isso
  `RemoteServers._path`, único lugar que emite bilhete, tira os parâmetros que
  levam credencial, pelo nome (`ApiKey`, `api_key`…) e pelo valor do token. Se o
  token sobrar em outro campo, mesmo codificado, não há bilhete.
- **Validade:** vídeo, 12 horas; capa e legenda não vencem. O stream leva
  `expires: true`, então o Hub pede outro a cada abertura.
- **HLS:** cada endereço do manifesto vira um bilhete, escrito **relativo ao
  manifesto** (`../<bilhete>/<nome>`): o gateway publica a rota sob `/catalog`, e
  o servidor não conhece esse prefixo. O Jellyfin e o Emby escrevem o token em
  `ApiKey`/`api_key` já no primeiro endereço; ele sai, e segue só no cabeçalho.
  Endereço fora do servidor vira linha em branco.
- **Tipo de conteúdo:** vídeo e áudio passam; o resto vira
  `application/octet-stream`, e capa só JPEG, PNG, WebP, GIF ou AVIF. HTML e SVG
  de um servidor rodariam na origem do Hub.

## Troca de conta

`POST /api/addons/servers/login` faz tudo que depende da rede **antes** de mudar
qualquer coisa: login, bibliotecas, leitura da pasta WebDAV e manifesto. Depois,
sem rede, uma transação troca juntos a credencial, a chave dos bilhetes, o índice
do WebDAV e o addon no registro. Falha em qualquer ponto deixa o servidor como
estava e encerra a sessão nova; a anterior só é encerrada depois do `commit`. Uma
resposta de erro quer dizer que nada mudou.

O que a conta anterior ainda tiver em curso não aparece na nova:

| O quê | Por que não vaza |
| --- | --- |
| Catálogo e busca que passaram do prazo | a **geração** da credencial está na URL do addon, que entra na chave do cache e na dos pedidos compartilhados: a gravação atrasada cai numa chave que ninguém lê |
| Pedido que ainda espera resposta | é refeito com a conta nova |
| Vídeo, capa, legenda e progresso | bilhete assinado com a chave antiga |
| Releitura do manifesto em segundo plano | `AddonRegistry.refresh` descarta o manifesto se a URL do addon mudou durante a leitura |
| Leitura da pasta WebDAV | só grava o índice se a chave ainda for a mesma |
| Ficha e fontes | não vão para o cache |

A geração sai da chave dos bilhetes por HMAC e não a revela. O registro é
publicado um instante antes do `commit`; quem chega pela geração nova nesse
intervalo espera a troca acabar.

## Cliente que não conhece o proxy

`playable` quer dizer "tem `url` que todo cliente abre", como na ADD-07. O
caminho do proxy é relativo, e o app Android atual só sabe completar o do motor
de torrent. Então quem abre `/api/addons/remote/` declara `remote=1` em
`catalog`, `search`, `meta` e `streams`; o Hub declara. Sem isso:

- a fonte sai com `playable: false`, sem `url` nem legendas, no fim da lista e
  com o motivo "atualize o aplicativo";
- pôster, fundo e miniatura do proxy saem vazios.

A regra está em `remote_servers.handle_get`. Um caminho escapa dela: o documento
de preferências é um só para todos os aparelhos, e um título que o Hub salvou nos
favoritos ou no "continuar assistindo" leva o endereço relativo. Tirá-lo ali
apagaria a capa também no Hub.

## Rotas

| Rota | Função | Quem pode |
| --- | --- | --- |
| `POST /api/addons/servers` | conecta e instala | controle ou escopo `addons` |
| `POST /api/addons/servers/test` | confere um guardado (`{id}`) ou o formulário, sem salvar | idem |
| `POST /api/addons/servers/login` | troca a credencial, no mesmo endereço | idem |
| `POST /api/addons/servers/plex/start`, `/status`, `/cancel` | login por código | idem |
| `POST /api/addons/progress` | `{stream, event, position, duration}`; eventos `start`, `progress`, `pause`, `stop` | controle ou escopo `catalog` |
| `GET /api/addons/remote/<bilhete>/<nome>` | vídeo, HLS e capa, com `Range` | o bilhete |
| `GET /api/addons` → `servers` | tipo, usuário, se há credencial, erro | leitura |

Atualizar e remover usam `/api/addons/refresh` e `/remove`. Exemplos em
`tests/fixtures/contracts/addons-servers*.json`, `addons-progress.json` e
`addons-streams-remote.json`. No progresso, `stream` é o endereço que está
tocando; `saved: false` quer dizer que o servidor não guarda posição.

## Segurança

- **Rede:** `https` em host público; `http` e rede local só com o host em
  `STREAMWORKS_ADDON_ALLOWED_HOSTS`. DNS conferido e preso à conexão, prazo
  total, tamanho limitado. Redirecionamento só em `GET`, conferido a cada salto,
  e sem a credencial quando muda de servidor. Login e progresso nunca são
  repetidos em outro endereço.
- **A permissão de rede local é da origem conectada** (esquema, host e porta),
  não da lista inteira. Um salto para outra origem só vale em `https` público:
  um servidor comprometido não alcança outro host liberado, nem outra porta do
  mesmo.
- **Endereço malformado** num redirecionamento (porta, host ou caminho) é
  recusado como `blocked` antes de conectar, aqui e em `addon_fetch`.
- **Limite de oito servidores:** conferido de novo na transação que grava; a
  sessão da inclusão recusada é encerrada.
- **Credencial:** `data/remote_servers.db`, 0600, como a das listas. Não sai em
  resposta, erro nem log, e o bilhete é apagado do log. Remover usa
  `secure_delete`: o valor é sobrescrito no arquivo.
- **Plex:** o token do servidor só segue para o endereço que responde
  `/identity` com o identificador escolhido.
- **XML do WebDAV:** até 8 MiB, lido com o expat, que recusa `DOCTYPE` em
  qualquer codificação; sem ele não há entidade. Só entra filho direto da pasta
  pedida.
- **Limites do WebDAV:** 6 níveis, 2 mil pastas, 20 mil arquivos, 2 minutos. O
  que passar fica de fora, e o cartão avisa.

## O que foi conferido, e contra o quê

Em 2026-12-28, com mídia sintética do FFmpeg:

| Servidor | Conferido | Não conferido |
| --- | --- | --- |
| Jellyfin 12.4.0 (contêiner) | tudo, inclusive no Chrome: MP4 direto e MKV convertido, posição lida de volta após pausar e fechar; HLS direto e pelo gateway (Caddy); nenhum bilhete com o token; bilhetes antigos recusados após novo login | versões anteriores |
| Emby 4.10.3.0 (contêiner) | login, chave, catálogo, conversão, legenda, posição; HLS direto e pelo gateway | navegador |
| Plex Media Server 1.43.6 (contêiner, sem conta) | bibliotecas, busca, episódios, arquivo, capa, legenda, `timeline` | **login por PIN**, escolha de endereço e **segmentos convertidos** |
| httpd 2.4 com `mod_dav` | leitura, `Range`, legenda, senha errada | token, Nextcloud e outros |

O login do Plex segue a documentação e foi testado só contra um serviço
sintético. A conversão devolveu o manifesto principal, mas o servidor não pôde
baixar os codecs de `plex.tv` na rede do teste.

A prova com o Jellyfin se repete com Docker e FFmpeg, fora do CI:

```bash
STREAMWORKS_LIVE_JELLYFIN=1 pytest tests/test_remote_jellyfin_live.py -s
```

Referências: [API do Jellyfin](https://api.jellyfin.org),
[API do Emby](https://dev.emby.media), [API do Plex](https://developer.plex.tv/pms/),
[RFC 4918 (WebDAV)](https://www.rfc-editor.org/rfc/rfc4918).

## Limites

- A posição só vai para o servidor; a dele não é lida ao abrir o título. O Hub
  retoma pela própria. Trazer a do servidor exige decidir conflitos (ADD-11).
- Jellyfin e Emby descartam a posição de título com menos de 5 minutos.
- Reprodução no mpv não envia progresso.
- WebDAV: MKV e AVI dependem do navegador, porque ninguém os converte.
- Plex com vários arquivos por filme só toca convertido, e só a legenda externa
  de texto aparece.
- Endereço do Plex que muda pede um login novo.

## SMB: análise e recomendação

SMB não entrou porque a biblioteca padrão não fala o protocolo.

| Opção | Tamanho (PyPI, 2026-12-28) | Avaliação |
| --- | --- | --- |
| `smbprotocol` 1.18.0 (MIT) | 0,13 MB, mais `pyspnego` e `cryptography` (4,9 MB, binário), `cffi` e `pycparser` | SMB 2 e 3, com assinatura e cifra. É a escolha, se um dia houver cliente próprio |
| `pysmb` 1.2.15 | 0,09 MB, mais `pyasn1` e `tqdm` | menor, mas sem SMB 3: tráfego sem cifra |
| `impacket` 0.13.1 | 1,8 MB e oito dependências, com Flask e LDAP | ferramenta de teste de invasão; superfície demais |
| Montagem pelo sistema (`cifs`) | nenhuma | o kernel cuida de cifra, cache e reconexão |

Riscos de um cliente no processo: dependência binária nova na imagem (o homelab
é x86-64-v1, a testar), senha de domínio guardada pelo Control Room, e a guarda
de rede de `addon_fetch`, que é de HTTP, refeita para outra porta e protocolo.

**Recomendação: não acrescentar biblioteca.** Monte o compartilhamento no
sistema, só leitura, e publique a pasta por WebDAV (o próprio NAS costuma ter) ou
por um Jellyfin, que também converte. Se a demanda aparecer, o próximo passo é um
conector de **pasta local** sobre a montagem, reusando o índice do WebDAV, com a
lista de pastas permitidas numa variável de ambiente.

## O que o Android precisará

O contrato está pronto; o app ainda não o usa. As fileiras já aparecem nele, sem
capa, e a ficha pede para atualizar o aplicativo. Falta:

1. declarar `remote=1` nas leituras de catálogo, busca, ficha e streams;
2. tratar `/api/addons/remote/` como já trata `/api/addons/torrent/`
   (`SERVER_STREAM_PATH` em `RemoteHubClient.kt`), no stream, no pôster, no
   fundo e na miniatura;
3. escolher a fonte pelo aparelho: `Original` quando ele decodifica o arquivo,
   mesmo com `web_ready: false`; senão a convertida;
4. pedir os streams de novo ao abrir, por causa de `expires: true`;
5. chamar `POST /api/addons/progress` ao começar, pausar e fechar, com o bearer
   de escopo `catalog`. Pelo gateway, `POST /catalog/api/addons/progress`.
