# Autenticação do catálogo e contrato v2

## Modelo de ameaça

O Control Room pode operar em uma LAN confiável ou ser publicado por TLS/VPN.
O catálogo contém URLs de reprodução e, fora da LAN, deve ser tratado como dado
privado. O token de controle da UI não é reutilizado: dispositivos Android usam
uma credencial separada, limitada a leitura dos endpoints de snapshot.

- `IPTV_CATALOG_AUTH_MODE=local-open` mantém acesso sem token por decisão
  explícita do operador e é apropriado somente em loopback/LAN confiável.
- `IPTV_CATALOG_AUTH_MODE=required` falha fechado. É obrigatório definir
  `IPTV_CATALOG_READ_TOKENS` com tokens aleatórios separados por vírgula.
- Para rotação sem downtime, publique `novo,antigo`, atualize os dispositivos e
  depois remova o antigo. A remoção e o restart revogam imediatamente o token.
- Use HTTPS ou VPN fora da LAN. Um bearer token sobre HTTP pode ser capturado.
- Tokens não entram em BuildConfig, URL, logs, diagnóstico ou backup Android. O
  app usa Android Keystore + EncryptedSharedPreferences e desabilita backup.

O “pareamento” inicial é a configuração conjunta de endpoint e token entregue
por canal confiável. QR/código de uso único pode ser acrescentado depois sem
mudar o bearer final; o servidor não oferece um endpoint anônimo de emissão.

## Publicação segura no host

No host de publicação, o contêiner do control-room só publica a porta
`8472` em `127.0.0.1`; o gateway (Caddy) o alcança pela rede do compose. Os
tokens ficam no `deploy/docker/.env` do host, com modo `0600`:

```dotenv
IPTV_CATALOG_AUTH_MODE=required
IPTV_CATALOG_READ_TOKENS=<resultado de openssl rand -hex 32>
```

Com `required`, o catálogo aceita o bearer de `IPTV_CATALOG_READ_TOKENS` ou o
token de um aparelho (`streamworks device-token create`, escopo `catalog`).
Sem nenhum dos dois configurado, a leitura responde `503` em vez de abrir. No
compose, `required` é o padrão quando o `.env` não define o modo. O
gateway (`deploy/docker/Caddyfile`) publica sob `/catalog` só as rotas listadas
em [Topologia de frontend](architecture/overview.md#topologia-de-frontend);
nenhum endpoint genérico `/api/*` nem mutação de controle passa por ele. No
Android, configure como endpoint base `https://<host>/catalog` e informe o
token por canal seguro.

Validação operacional mínima, no host:

```bash
docker ps --filter name=control-room --format '{{.Names}} {{.Ports}}'
curl -o /dev/null -sS -w '%{http_code}\n' \
  https://<host>/catalog/api/catalog-v2/manifest
curl -o /dev/null -sS -w '%{http_code}\n' \
  -H "Authorization: Bearer $TOKEN" \
  https://<host>/catalog/api/catalog-v2/manifest
```

A porta deve aparecer como `127.0.0.1:8472->8472/tcp`, a primeira requisição
deve retornar `401` e a segunda `200`. Não use `curl -v`, pois ele imprime o
bearer token.

## Catálogo v2

`GET /api/catalog-v2/manifest` retorna metadados pequenos, `run_id`, ETag e uma
lista de chunks. Cada descritor fixa caminho, categoria, página, bytes e SHA-256.
Chunks são JSON imutável, cacheável por um ano e opcionalmente comprimido com
gzip. O hash sempre cobre o corpo descomprimido.

O Android baixa cada chunk em streaming para temporário, impõe limites, valida
tamanho/hash/contrato/run e só então renomeia. Chunks pelo mesmo hash são
reutilizados; um manifesto `304` não transfere catálogo. O cache principal usa
`AtomicFile`, portanto cancelamento, JSON inválido, ENOSPC ou hash incorreto não
destroem a última geração válida. O produtor mantém duas gerações v2 em memória
para transferências em andamento e rollback.

### Recorte por país

`GET /api/catalog-v2/manifest?country=XX` (duas letras ASCII, maiúsculas ou
minúsculas) devolve o mesmo contrato só com os cards que têm edição do país,
pela regra do índice único: `country` do card ou um item de `countries`.

Dentro de cada card mantido:

- ficam as variantes do país, na ordem original, e depois as variantes sem
  país, também na ordem original;
- se o card não tem nenhuma variante do país nem sem país (o corte de
  variantes do catálogo móvel tirou a edição), ele vai inteiro, sem mudança;
- `primary` é a primeira variante que ficou;
- `country` do card é o país pedido quando ficou alguma variante dele; se só
  ficaram variantes sem país, o valor original é mantido;
- `countries` são os países das variantes que ficaram, sem repetir, na ordem
  delas;
- `variant_count`, `qualities` e `quality` descrevem o que ficou;
- um card com variante malformada (que não é objeto) vai inteiro, como no
  catálogo sem recorte.

Categorias, contagens, `channelCount`, `sourceCount` e emissoras saem só dos
cards mantidos, e categoria vazia some. O manifesto traz `"country": "XX"` e o
mesmo `run_id` do catálogo inteiro. Os chunks do recorte têm o id prefixado
pelo país (`/api/catalog-v2/chunks/<run_id>/BR.<hash>`), e um id não vale no
outro escopo (404). O ETag do recorte é diferente do ETag do catálogo inteiro
e estável para o mesmo `(run, país)`. Autenticação, limites e `Cache-Control`
são os mesmos.

Erros:

| Pedido | Resposta |
| --- | --- |
| `country` que não é um código de duas letras, vazio ou repetido | 400 |
| código bem formado sem nenhum card no run vigente | 404 `{"ok": false, "error": "country_not_available", "country": "XX"}` |
| chunk de recorte de outro run, de país sem card ou com id de outro escopo | 404 |

O 404 de país sem card sai antes de qualquer montagem: nada é construído nem
guardado. Os países com card são anotados quando a geração completa é montada.

Sem `country`, manifesto, chunks e ETag são byte a byte os de antes. O recorte
sai da geração completa já em memória e fica guardado para até dois países do
run vigente; um terceiro tira o menos usado recentemente, e o pedido de um
chunk de recorte que saiu do cache o monta de novo. Recorte de run anterior
não é guardado nem servido.

O orçamento de bytes do catálogo móvel vale para cada recorte, e não para o
catálogo de onde ele sai: canal do país que ficou fora da prateleira "todos" do
catálogo inteiro volta a concorrer no recorte. Os cards cortados ficam
comprimidos junto da geração completa e não aparecem no manifesto dela. Até
2026-12-24 o recorte herdava o corte do mundo inteiro e perdia canais do país
justamente nos runs com mais canais estrangeiros (AUD-55).

A troca de run esvazia a geração completa e os recortes. Para o primeiro
aparelho depois de uma publicação não pagar a carga da playlist, a geração e
o recorte dentro do tempo de leitura dele (12 s no app Android), uma ronda a
cada 30 s confere o run e remonta a geração completa do run vigente e os recortes dos últimos
países pedidos (até dois). Ela só trabalha depois que algum aparelho pediu o
v2 naquele processo: o backend do Hub de mesa, que não recebe pedidos do v2,
não monta nada, e depois de reiniciar o servidor o primeiro pedido ainda monta sob
demanda.

O endpoint v1 permanece disponível durante a compatibilidade. O cliente tenta
v2 primeiro e registra o fallback v1; `401/403` nunca cai para v1 nem standalone.
Rollback operacional é `streamworks snapshot-rollback`, que move o ponteiro
atômico `current.json` para a geração anterior depois de conferir os SHA-256 do
manifesto alvo (dry-run por padrão). `catalog-rollback` é outra coisa: ele
desfaz apenas a troca de modo do catálogo e não muda o que os clientes leem.
Procedimento, limites e ensaios medidos em
[Catálogo e snapshots](operations/catalog.md).

## Tokens por aparelho (catálogo + favoritos)

Desde 2026-11-14 (HUB-F5-ANDROID) cada aparelho pode ter um token próprio,
emitido no Hub em **Configurações → Aparelhos** ou pela CLI:

```bash
streamworks cli device-token create --label "TV da sala"   # mostra o token uma vez
streamworks cli device-token list
streamworks cli device-token revoke --id <id>
```

- O token (`swd_` + 256 bits) só aparece na emissão; `data/device-tokens.json`
  (0600) guarda o SHA-256, nome, escopos, criação, último uso (resolução de
  1 h) e revogação. Revogar um aparelho não afeta os outros.
- Escopos: `catalog` (snapshot v1, manifesto e chunks v2 em modo `required`)
  e `preferences` (`GET`/`POST /api/preferences`). O padrão é os dois. Com
  `catalog` o aparelho também relata a reprodução
  (`POST /api/playback-events`, abaixo). O bearer de aparelho não autoriza
  nenhuma outra mutação nem a gestão de aparelhos, que continua exigindo o
  token de controle.
- O gateway publica `/catalog/api/preferences` só com `GET`/`POST`, corpo de
  até 2 MB e sem repassar `Cookie`, `X-IPTV-Control-Token` nem `Origin`.
- `IPTV_CATALOG_READ_TOKENS` continua valendo para leitura do catálogo; com
  modo `required` basta haver tokens globais **ou** aparelhos cadastrados.

No Android, informe o endpoint `https://<gateway>/catalog` e o token do
aparelho. O app sincroniza favoritos e recentes com o Hub (última escrita
vence pelo `updated_at`, como na PWA) depois de cada sincronização do catálogo
e 2 s após uma mudança local; `vod_progress`, `progress` e campos
desconhecidos do documento são preservados. Um token só de catálogo recebe 401 em
`/api/preferences`: o app mostra o motivo e suspende novas tentativas até o
token ser trocado.

## Eventos de reprodução (AUD-19, PIPE-08)

O funil de cada run termina na publicação; o último degrau, "o usuário
conseguiu assistir?", vem dos clientes. Cada tentativa de reprodução vira um
evento em `POST /api/playback-events`:

```json
{"events": [
  {"id": "<id único do evento>", "kind": "vod", "outcome": "started",
   "startup_ms": 1800, "client": "android", "run_id": "<run do item>"},
  {"id": "<outro id>", "kind": "live", "outcome": "failed",
   "error": "http_403", "client": "tv"},
  {"id": "<terceiro id>", "kind": "live", "outcome": "ended", "client": "hub",
   "watched_ms": 5400000, "stalled_ms": 4200, "stalls": 2, "switches": 1}
]}
```

- `outcome` é `started` quando o player chegou ao primeiro quadro e `failed`
  quando desistiu antes disso. Erro no meio da reprodução não conta.
- `ended` fecha a sessão de quem abriu: tempo com a imagem andando, tempo
  parado, travadas e trocas de fonte que o player fez sozinho. Os quatro
  campos são inteiros e obrigatórios. Regras iguais no Hub e no Android:
  - a conta começa na primeira imagem; a demora da abertura é o `startup_ms`;
  - pausa, salto na linha do tempo e tela de erro não somam em nenhum lado;
  - espera de menos de 0,4 s não é travada;
  - uma queda é uma travada só, com reconexão e troca de fonte incluídas;
  - a sessão atravessa a troca automática e termina quando o usuário escolhe
    outra coisa ou fecha o player. Menos de 1 s não é relatado, e o app morto
    pelo sistema com o vídeo aberto perde a sessão.
- O evento não leva URL, nome de canal nem título. `error` e `client` são
  rótulos curtos (`[a-z0-9_.-]`, até 40 caracteres); o resto vira
  `desconhecido` ou `outro`.
- `run_id` é opcional: sem ele, conta no run publicado do tipo (`live` ou
  `vod`) na hora em que o evento chega.
- O `id` evita contagem dupla quando o cliente reenvia um lote cuja resposta
  se perdeu. Até 200 eventos e 64 KB por pedido.
- Autoriza com o bearer de aparelho (escopo `catalog`, o padrão) ou com o
  token de controle do Hub. O gateway publica `/catalog/api/playback-events`
  só com `POST`, corpo de até 64 KB e sem repassar `Cookie`,
  `X-IPTV-Control-Token` nem `Origin`.

O control-room soma os eventos em `data/playback-stats/<tipo>-<run>.json` e
apaga o arquivo de um run sem evento novo há 90 dias. O `publish_to_host.sh`
traz esses arquivos para a máquina de cálculo a cada ciclo e grava a seção
`playback` no `funnel-<run>.json` (`run_funnel.py --refresh-playback`), com
tentativas, taxa de sucesso, abertura p50 e p90, falhas por motivo e, em
`sessoes`, travadas por hora, tempo travado e trocas de fonte (no total e por
cliente).
