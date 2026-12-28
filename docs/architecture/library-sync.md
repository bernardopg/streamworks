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
- **Sem URL de stream.** Ela vence, muda de fonte e costuma levar credencial. O
  servidor só guarda os campos acima; capa com usuário, senha ou consulta na
  URL é descartada. Cada aparelho busca as fontes de agora pelo id.

O id `vod_…` vem da fonte e pode mudar quando o catálogo é refeito. `ids`
cobre a troca enquanto uma das fontes conhecidas continuar publicada.

## Conflito

Vence a marca mais nova **por título**. O `updated_at` do documento só decide
favoritos, recentes e navegação: um aparelho com os favoritos atrasados ainda
entrega o filme que acabou de ver.

`watch_progress.merge` é o máximo de uma ordem total sobre os registros (marca,
excluído, concluído, posição, conteúdo). Por isso é comutativa, associativa e
idempotente, o que `tests/test_watch_progress.py` confere com Hypothesis. O que
depende do relógio e a poda ficam fora dela.

| Caso | O que acontece |
| --- | --- |
| Relógio adiantado | Marca mais de 2 min à frente vira a hora do servidor. A resposta devolve a marca aceita e o Hub a adota, para não reenviar a errada |
| Relógio atrasado | O Hub grava sempre com marca maior que a do registro que ele está substituindo |
| Relógio do servidor corrigido para trás | O registro salvo no futuro fica 1 ms atrás da escrita que chega |
| Exclusão | O registro vira `{"updated_at", "deleted": true}` e vence o aparelho atrasado. Assistir de novo depois vale |
| Documento anterior ao campo | `vod_progress` é convertido na leitura, sem a URL |
| Cliente que não conhece `progress` | Ausência nunca é exclusão: o que ele não manda fica como está |

O Hub anterior à ADD-11 lê e grava `vod_progress`. O servidor continua a
aceitá-lo (só entra o que for mais novo) e devolve nele os 50 títulos do catálogo
mais recentes em andamento, sem URL. Naquele Hub, tirar um título da lista não
chega aos outros aparelhos, porque o formato não distingue exclusão de
desconhecimento.

### Limites e poda

- 1.000 títulos, lápides inclusive, e 256 KiB de JSON. Acima disso saem os mais
  antigos. O limite é separado do 1 MiB do resto do documento, para um filme não
  impedir de salvar um favorito.
- A lápide dura 90 dias. Um aparelho desligado há mais tempo pode trazer de volta
  um título excluído.
- O corpo aceito pelo gateway em `/catalog/api/preferences` subiu de 1 para
  2 MB, porque o Android devolve o documento inteiro.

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
recentes; a consulta só se repete quando muda a lista de episódios vistos.
Episódio visto antes da ADD-11 não tem registro e não conta.

## Exportar e importar

`GET /api/library/export` devolve `{"format": "streamworks-library",
"version": 1, "favorites", "progress", "addons"}`.
`POST /api/library/import` recebe `{"document", "apply"}`; sem `apply` só
devolve o resumo.

- Favorito sai sem URL, cabeçalho nem nome da fonte. URL de lista leva usuário e
  senha no caminho, e não há como reconhecer todas. O Hub reencontra o canal pela
  chave do grupo.
- A URL de um addon só sai quando é a raiz do servidor
  (`https://host/manifest.json`), porque no protocolo a configuração é um pedaço
  do caminho. Host com cara de identificador também fica de fora. Nos outros
  casos vai o nome, com `needs_url`.
- Importar só acrescenta: favorito que já existe fica como está, o progresso
  passa pela mesma mesclagem e lápide no arquivo é ignorada.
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
| Por título | Um evento de andamento e um de "assistido"; o novo andamento substitui o anterior |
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
- os 50 min de reconhecimento de repetição.

## App Android

O app não mudou e continua compatível. Ele lê `favorites` e `history`, ignora os
campos que não conhece e devolve o documento que acabou de ler
(`PreferencesDocument.build`), então `progress` volta intacto; se outro aparelho
gravou nesse meio-tempo, a mesclagem por título descarta a cópia antiga. O
documento cabe no limite de 2 MiB da leitura dele.

Para sincronizar o progresso o app precisará:

1. ler `progress` e gravar com `POST /api/preferences {"progress": {…}}` (mesmo
   token e escopo `preferences`, já aberto no gateway);
2. usar as chaves acima: `vod:vod_…` vira `vod_…`, e título de addon é
   `addon:<movie|episode>:<id>`;
3. tirar da lista com `deleted`, nunca omitindo o título;
4. gravar com marca maior que a do registro conhecido e adotar a da resposta;
5. aceitar favorito com `url` vazia, que uma importação produz até o Hub
   reencontrar o canal. Hoje `decodeChannel` o ignora, e um envio seguinte do app
   o tiraria do documento.
