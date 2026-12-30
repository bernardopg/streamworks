# Progresso, exportação e acompanhamento entre aparelhos

Desenho da [ADD-11](../../.tasks/addons/ADD-11-tracking-sync.md). O guia de uso
está em [integrations/addons.md](../integrations/addons.md).

| Parte | Onde |
| --- | --- |
| Registro por título, mesclagem, poda | `src/watch_progress.py` |
| Documento sincronizado e rota | `src/hub_preferences.py`, `/api/preferences` |
| Exportar e importar | `src/library_transfer.py`, `/api/library/*` |
| Contas, fila e rotas do Trakt e do SIMKL | `src/tracking.py`, `/api/tracking*` |
| Conversa com cada serviço | `src/tracking_services.py` |
| Hub | `lib/library.ts`, `hooks/useLibrary.ts`, `lib/nextEpisodes.ts`, `lib/addonPlayback.ts`, `lib/tracking.ts` |

## O registro de progresso

O documento de `/api/preferences` ganhou o campo `progress`, um mapa de título
para registro:

```json
{
  "addon:episode:tt7654321:1:2": {
    "updated_at": 1700000000000,
    "position": 1830.5,
    "duration": 3600,
    "finished": false,
    "kind": "episode",
    "title": "Maré · T1E2",
    "series_id": "tt7654321",
    "season": 1,
    "episode": 2,
    "addon_type": "series"
  }
}
```

- **Chave:** a do título, a mesma em qualquer aparelho. Título de addon é
  `addon:<movie|episode>:<id>`; filme e episódio do catálogo usam o id `vod_…`.
- **Obrigatórios:** `updated_at` (ms), `position` e `duration` (segundos).
  `finished` diz se foi visto até o fim (95%).
- **Opcionais:** `kind`, `title`, `logo`, `ids` (até seis outras fontes do
  mesmo título), `series_id`, `series_title`, `season`, `episode`,
  `addon_type`, `imdb` e `tmdb` (em episódio, os da série).
- **Sem URL de stream no progresso.** Ela vence, muda de fonte e costuma levar credencial. O
  servidor só guarda os campos acima; capa com usuário, senha ou consulta na
  URL é descartada. Cada aparelho busca as fontes de agora pelo id.

O **histórico** é a exceção que continua: `history` ainda leva a URL e os
cabeçalhos de filme e título de addon, como antes. O app Android 1.28 descarta
item sem `url` (`PreferencesDocument.decodeChannel`) e regrava a lista sem ele,
então tirá-los agora apagaria esses recentes. O registro está em
[BUGS.md](../../.tasks/testing/BUGS.md).

O id `vod_…` vem da fonte e pode mudar quando o catálogo é refeito. `ids`
cobre a troca enquanto uma das fontes conhecidas continuar publicada.

## Conflito

Vence a marca mais nova **por título**. O `updated_at` do documento só decide
favoritos, recentes e navegação: um aparelho com os favoritos atrasados ainda
entrega o filme que acabou de ver.

`watch_progress.merge` é o máximo de uma ordem total sobre os registros: marca,
excluído, concluído, posição, duração e, por fim, o conteúdo campo a campo, com
texto comparado em UTF-16. O Hub usa a mesma ordem (`lib/progressOrder.ts`), e os
dois lados leem os mesmos casos em `tests/fixtures/progress-order.json`: num
empate de marca, servidor e aparelhos ficam com o mesmo registro. A mesclagem é
comutativa, associativa e
idempotente, o que `tests/test_watch_progress.py` confere com Hypothesis. O que
depende do relógio e a poda ficam fora dela.

| Caso | O que acontece |
| --- | --- |
| Relógio adiantado | Marca mais de 2 min à frente vira a hora do servidor. A resposta devolve a marca aceita e o Hub a adota, para não reenviar a errada |
| Relógio atrasado | O Hub grava sempre com marca maior que a última conhecida, no título e no documento (favoritos, recentes e navegação) |
| Relógio do servidor corrigido para trás | O registro salvo no futuro fica 1 ms atrás da escrita que chega |
| Exclusão | O registro vira `{"updated_at", "deleted": true}` e vence o aparelho atrasado. Assistir de novo depois vale |
| Documento anterior ao campo | `vod_progress` é convertido na leitura, sem a URL |
| Cliente que não conhece `progress` | Ausência nunca é exclusão: o que ele não manda fica como está |

### Versões misturadas

O Hub anterior à ADD-11 lê e grava `vod_progress`. O servidor continua a
aceitá-lo (só entra o que for mais novo) e devolve nele os 50 títulos do catálogo
mais recentes em andamento, sem URL, enquanto couberem no
1 MiB que o servidor antigo aceita. Naquele Hub, tirar um título da lista não
chega aos outros aparelhos, porque o formato não distingue exclusão de
desconhecimento.

O contrário também acontece: Hub novo com servidor 1.28, que troca o progresso
inteiro pelo que recebe.

- O Hub relê o servidor antes de cada envio e devolve tudo o que ele tinha,
  inclusive o que não entende. Muda só o que foi visto depois neste aparelho; sai só
  o que a pessoa terminou ou tirou da lista nele e, acima dos 1.000 títulos que
  aquele servidor aceita, o mais antigo. Título novo que não cabe no 1 MiB espera
  no aparelho. O que outro Hub 1.28 excluiu pode voltar, porque o formato não
  registra a exclusão.
- Para o servidor atual, `vod_progress` vai nulo. Se um 1.28 tomou o lugar dele com
  a página aberta, ele recusa o documento inteiro (400) e não grava nada. O Hub
  relê, reconhece o formato e envia de novo. Fechar a página no meio não perde
  nada.

### Um só ponto de escrita

Uma versão que não consegue validar o arquivo o lê como vazio. Por isso toda troca
do documento passa por `hub_preferences._write`, que relê o conteúdo final pelas
regras desta versão e pelas da 1.28.0, inclusive o tamanho em bytes, antes da troca
atômica. Se alguma delas o recusaria, a gravação falha e o arquivo fica como estava.

`tests/test_preferences_never_lose_data.py` confere a invariante com sequências
aleatórias de semente fixa: importar, gravar de cliente antigo e novo, soltar
favorito em espera, falha de escrita e volta de versão, com os limites reduzidos
para o documento viver perto deles. Favorito e progresso só somem por ação da pessoa
ou pela poda descrita abaixo. A volta de versão tem uma perda conhecida: ao gravar,
a 1.28.0 só mantém os títulos da cópia legada.

### Favoritos: a revisão lida

Favoritos são trocados por inteiro, então um aparelho atrasado que só abriu um
canal apagava os favoritos feitos nos outros. A resposta de `/api/preferences`
traz agora `revision`, que identifica a lista, e o Hub a devolve no `POST`:

- igual à corrente: vale a regra da marca do documento;
- diferente: nada é trocado (`saved: false`). O aparelho junta a lista do
  servidor com o que mudou nele desde a última leitura e envia de novo;
- ausente: regra antiga, para o app Android até a 1.28.0 e o Hub da mesma época.

`revision` fica ao lado de `preferences`, não dentro. O Android até a 1.28.0
devolve o documento que acabou de ler junto com a lista **dele**, e uma revisão
ali diria que ele viu favoritos que nunca mesclou.

### Limites e poda

- 1.000 títulos, lápides inclusive, e 256 KiB de JSON. Acima do número saem os
  mais antigos. Acima do tamanho saem primeiro capa, nomes e outras fontes,
  começando pelos já vistos e mais antigos; a posição é a última coisa a sair.
  Título que o servidor não guardou não é reenviado até ser visto de novo. O limite é separado do 1 MiB do resto do documento, para um filme não
  impedir de salvar um favorito.
- A lápide dura 90 dias. Um aparelho desligado há mais tempo pode trazer de volta
  um título excluído.
- O corpo aceito pelo gateway em `/catalog/api/preferences` subiu de 1 para
  2 MB, porque o Android devolve o documento inteiro. O servidor recusa corpo
  acima de 2 MiB com 413, também fora do gateway.

### Voltar para a versão anterior

O arquivo continua legível pela 1.28: favoritos, recentes, navegação e os títulos
em andamento da cópia legada. O teste usa o módulo daquela versão
(`tests/support/hub_preferences_1_28.py`). Ela descarta o campo `progress` na
primeira gravação.

Antes da primeira gravação migrada, o servidor copia o original para
`data/hub-preferences.antes-do-progresso-<data em ms>.json` (0600). Arquivo que
não dá para ler também é copiado, com `ilegivel` no nome. Se a cópia falhar, nada
é gravado. As cópias nunca são apagadas e, como o original, podem conter URL com
credencial.

Para recuperar também os títulos de addon e as posições do momento da migração:

1. pare o servidor;
2. guarde o `hub-preferences.json` atual com outro nome;
3. copie o arquivo `antes-do-progresso` para `hub-preferences.json`;
4. suba a versão anterior.

O que mudou depois da migração fica só no arquivo guardado no passo 2. Um
aparelho aberto com marca mais nova publica a lista dele em seguida.

### Quando grava

Durante a reprodução o Hub guarda a posição no aparelho a cada 5 s e manda ao
servidor no máximo a cada 20 s, só os títulos que mudaram:
`POST /api/preferences` com `{"progress": {…}}` em vez de `{"preferences": …}`.
A resposta traz como ficou cada título enviado. Pausar, sair do player, esconder
e fechar a página mandam na hora, com `keepalive`. Sem servidor, o progresso
fica no aparelho e tenta de novo a cada 60 s.

O outro aparelho busca o documento ao abrir, ao voltar para a página e a cada
60 s com ela visível. É o atraso máximo entre pausar num e ver no outro.

## Próximos episódios

A fileira sai do progresso, sem estado próprio. Para cada série vale o episódio
com a marca mais nova:

- parou no meio: a série já está em "Continuar assistindo" e não entra;
- foi até o fim: entra o seguinte, na mesma temporada ou na próxima, se ele não
  tiver registro.

O seguinte vem de `/api/vod/series/<id>/episodes` ou da ficha do addon, e
episódio com data de estreia no futuro não aparece. São até oito séries, as mais
recentes, com três consultas ao mesmo tempo. Cada uma custa um pedido, ou dois
quando a temporada acabou: 16 no pior caso. A consulta só se repete quando muda a lista de episódios vistos.
Episódio visto antes da ADD-11 não tem registro e não conta.

## Exportar e importar

`GET /api/library/export` devolve `{"format": "streamworks-library",
"version": 1, "favorites", "waiting", "progress", "addons"}`.
`POST /api/library/import` recebe `{"document", "apply"}`; sem `apply` só
devolve o resumo.

- Favorito sai sem URL, cabeçalho nem nome da fonte. URL de lista leva usuário e
  senha no caminho, e não há como reconhecer todas.
- Capa só sai de serviço público conhecido (TMDB, Metahub, TheTVDB, Amazon). A de
  painel de lista leva a credencial no caminho, como o stream.
- A URL de um addon só sai quando é a raiz do servidor
  (`https://host/manifest.json`), porque no protocolo a configuração é um pedaço
  do caminho. Host com cara de identificador também fica de fora. Nos outros
  casos vai o nome, com `needs_url`.
- Importar só acrescenta, numa operação só: favorito e título que já existem não
  saem, nem para dar lugar aos do arquivo. Os novos entram do mais recente ao mais
  antigo até acabar o espaço, e o resumo conta o que ficou gravado (`over_limit` é
  o que não coube). Lápide no arquivo é ignorada.
- O canal do favorito é resolvido no catálogo durante a importação, sem trocar de
  país. O que não está no catálogo espera em `data/hub-favorites-waiting.json`,
  fora do documento, e entra na lista quando o canal reaparece. O que não coube nos
  500 da lista espera por uma vaga no mesmo lugar, que tem os mesmos limites: a leitura das
  preferências confere uma vez por catálogo novo. Um favorito com `url` vazia no
  documento seria apagado pelo Android 1.28. O documento é gravado antes da espera: interrompida no meio, a operação pode
  ser repetida sem perder nem duplicar.
- A exportação leva a lista em `favorites` e os que esperam em `waiting`, então a
  de uma biblioteca cheia volta inteira. O corpo da importação vai até 4 MiB.
- O servidor não instala addon pelo arquivo. O Hub mostra as URLs no resumo e,
  depois da confirmação, usa a rota comum de instalação, com a mesma guarda de
  rede.

## Trakt e SIMKL

Desligados por padrão. São precisos o Client ID do aplicativo da própria pessoa
(`TRAKT_CLIENT_ID`, `TRAKT_CLIENT_SECRET` se houver, `SIMKL_CLIENT_ID`) e a conta
conectada. Nenhum identificador vem embutido.

- **Segredos.** Os identificadores ficam em `src/secret_store.py`. Os tokens
  ficam em `data/tracking.db` (0600), como as contas das listas em `addons.db`. A
  API diz conectado ou não. O código de dispositivo do login fica só na memória.
  Mensagem de erro é sempre texto nosso: a do serviço pode repetir o token.
- **Desligado é silêncio.** Com a conta pausada nenhum pedido sai: nem entrega,
  nem lista, nem renovação. O estado é conferido de novo depois de renovar o token e na hora da entrega.
  Pausar, trocar e desconectar esperam a entrega em curso (até 15 s): quando
  terminam, nada mais sai.
- **A fila é da conta.** Ao entrar, o servidor pergunta quem é: `user.ids.uuid` no
  Trakt, `account.id` no SIMKL. Entrar de novo na mesma conta mantém a fila. Conta
  diferente, ou que o serviço não confirmou, descarta a fila e o registro do que
  já saiu. A lista "para assistir" também é da conexão que a pediu: resposta atrasada da
  conta anterior é descartada. Cancelar um login não mexe na conta que já existe.
- **Rede.** Os pedidos usam `addon_fetch.exchange`: mesma guarda de SSRF, tamanho
  e prazo da busca de addons, e redirecionamento é falha, porque o pedido leva
  credencial.
- **Login.** O servidor pede o código e a tela pergunta por ele no intervalo que o
  serviço definiu. Cancelar no meio descarta o token que chegar depois.
- **Renovação (Trakt).** Uma hora antes de vencer, ou uma vez depois de um 401.
  Uma trava evita que dois pedidos gastem o mesmo `refresh_token`, que só vale
  uma vez. Renovação recusada pede novo login e guarda a fila; falha de rede não.
- **SIMKL usa o PIN (V1).** Existe um V2 com renovação, que o serviço recomenda.
  O V1 não pede segredo do aplicativo e a documentação consultada o
  descreve por inteiro. O token dele dura anos e não tem renovação.
- **O que é enviado.** Só título com id do IMDb ou do TMDB. O nome que vem de
  lista é sujo e marcaria outro título na conta. A partir de 80% o serviço conta
  como assistido; parar antes é enviado como pausa.

### Fila

`data/tracking.db` guarda os eventos e uma thread os entrega; o player nunca
espera o serviço.

| Regra | Valor |
| --- | --- |
| Tamanho | 200 por serviço; sai primeiro o andamento, depois o "assistido" mais antigo |
| Por título | Um evento de andamento, substituído pelo seguinte, e um "assistido" por reprodução |
| Validade | início 5 min, pausa 24 h, assistido 30 dias |
| Nova tentativa | 30 s, dobrando até 1 h, ou o `Retry-After` do serviço |

Para não marcar duas vezes:

1. cada reprodução tem um identificador, e só o primeiro "assistido" dela entra;
2. 409 do serviço (acabou de ser marcado) encerra o evento;
3. se o pedido saiu e a resposta se perdeu, o evento é repetido por 50 min,
   enquanto o serviço reconhece a repetição, e depois é descartado. Nesse caso
   raro a marcação pode faltar: preferimos isso a duplicá-la.

Evento entregue com atraso é marcado com a hora da entrega, não a da reprodução.

### O que não foi conferido

O cliente foi testado contra um serviço sintético
(`tests/support/tracking_server.py`), não contra o Trakt nem o SIMKL. O formato
segue a documentação oficial:

- Trakt: [autenticação](https://developer.trakt.tv/docs/authentication-oauth),
  [hosts](https://developer.trakt.tv/docs/api-url),
  [limites](https://developer.trakt.tv/docs/rate-limiting) e a
  [referência anterior](https://trakt.docs.apiary.io/) para o scrobble e os
  códigos do login;
- SIMKL: [PIN](https://api.simkl.org/api-reference/pin),
  [parâmetros obrigatórios](https://api.simkl.org/conventions/headers),
  [scrobble](https://api.simkl.org/guides/scrobble) e
  [listas](https://api.simkl.org/guides/sync).

As páginas foram consultadas por resultados de busca, não abertas por inteiro.
Confira com uma conta real, antes de anunciar o recurso:

- login do Trakt sem `client_secret` e o `redirect_uri` da renovação;
- corpo do scrobble de episódio no SIMKL (`season` e `number`) e o formato da
  lista "para assistir";
- o caminho do id da conta (`user.ids.uuid` no Trakt) e o método de
  `/users/settings` no SIMKL. Sem o id, a única consequência é descartar a fila ao
  entrar de novo;
- os 50 min de reconhecimento de repetição.

## App Android

O Android usa a mesma sincronização de favoritos e recentes para buscar o
progresso ao entrar no app, ao voltar e a cada 60 s em primeiro plano.
A ficha e o player consultam o ponto local mais novo entre título e fontes.
O id local `vod:vod_…` vira `vod_…`. Para um episódio de addon, o tipo
`series` da consulta de fontes vira `episode` na chave do progresso.

Durante a reprodução, o player salva no aparelho a cada 5 s. A posição e a
indicação de envio pendente ficam na mesma edição das preferências locais.
Só as mudanças vão no POST de `progress`, com intervalo de 20 s durante a
reprodução. Pausar, sair, trocar de título e ir para segundo plano antecipam
o envio. Sem rede ou com servidor sem `progress`, o ponto fica no aparelho
para a próxima sincronização compatível. O documento antigo continua levando
`vod_progress` e os campos desconhecidos. Dentro de `progress`, o Android
aplica a lista de campos e os limites de `watch_progress.clean_record` tanto
na leitura quanto nos dois tipos de envio.

A partir de 95% o título fica concluído. Voltar aos primeiros 5 s de um
título em andamento grava uma exclusão. Uma resposta que corrige o relógio
vale apenas para a versão enviada. Se o player avançou enquanto esperava,
o ponto novo continua pendente. Canais ao vivo não entram no mapa.

Cada endereço base normalizado tem seu próprio arquivo de progresso e
pendências. Trocar o endereço, desconectar ou reparear cancela a sincronização
em curso. Ao voltar ao mesmo servidor, o app pode reenviar o que ficou
pendente nele. A cópia local do que foi assistido neste aparelho permite
retomar depois da troca, sem importar registros recebidos de outro servidor.
O primeiro pareamento não publica o histórico do modo sem servidor. Só uma
nova reprodução com o servidor configurado cria uma pendência para ele.

O ponto das versões até a 1.28 participa da primeira gravação com sua duração
e data originais, e o registro antigo é apagado: com a data de um relógio
adiantado, ele venceria a que o servidor corrigiu. Por isso uma versão
anterior, instalada por cima, não encontra os pontos já migrados.

Ao excluir, o Android envia uma lápide por fonte do título, pois a lápide não
carrega `ids` e o servidor mescla por chave. As fontes são achadas seguindo as
listas nos dois sentidos (A cita B, B cita C). Regras dessa busca:

- Vale a lista que o registro guarda agora. Uma ligação que o catálogo desfez
  deixa de contar.
- Registros com temporada, episódio ou tipo diferentes nunca são o mesmo
  título, mesmo que uma lista os ligue.
- A identidade acompanha a busca. Uma fonte sem registro próprio, citada por
  dois episódios, não leva de um ao outro.
- O índice guarda os dois sentidos. A fonte que sai da lista deixa de apontar
  para o título, e a exclusão conserva só as ligações que valiam antes dela.
- Uma lista não passa de um servidor para outro. Da cópia local entra só a
  posição.
- Cada lápide fica acima da data da própria fonte, não da maior de todas: o
  servidor corta a data que passa de dois minutos no futuro, e uma data só
  derrubaria a exclusão das outras fontes. O Hub faz igual.

A sincronização poda os arquivos locais em segundo plano mesmo sem servidor
ou com uma versão antiga, mantendo mil títulos por arquivo: primeiro os que
ainda não chegaram ao servidor, depois os mais recentes.

### Favoritos no Android

O app guarda quais favoritos leu por último e de qual servidor
(`UserPrefs.mergeRemote`). A cada sincronização:

1. lê o documento e a `revision`;
2. junta as listas: entra o que foi favoritado aqui e o que apareceu lá; sai o
   que foi desmarcado de um dos lados depois da última leitura. Servidor que ele
   nunca leu, ou que responde com marca zero, não desmarca nada;
3. envia só se houver algo daqui, com a `revision` que acabou de ler. Se outro
   aparelho gravou no meio, junta de novo, até três vezes. Depois disso, deixa
   para a próxima sincronização.

Consequências:

- na primeira sincronização depois de atualizar o app, ou ao voltar a um
  servidor depois de usar outro, um favorito desmarcado em outro aparelho pode
  reaparecer uma vez. A escolha é não perder favorito;
- resposta perdida: o app anota o que ia enviar, então o que a pessoa desmarcar
  aqui depois continua desmarcado. Se, antes da próxima leitura, outro aparelho
  desmarcar um favorito que só esse envio levou, ele volta uma vez: sem um
  identificador por operação, o servidor não diz se o envio chegou. O Hub tem o
  mesmo limite;
- no limite de 500, ficam os que o servidor já tem, inclusive os que o app não lê;
- favorito que o app não sabe ler volta no envio como veio;
- os recentes seguem a marca do documento: vale a lista mais nova;
- com servidor até a 1.28.0, sem `revision`, continua a regra antiga, e a lista
  lida antes é esquecida.

Continua pendente no Android a leitura de itens de histórico sem `url`.
