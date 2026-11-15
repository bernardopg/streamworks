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

## Publicação segura no droplet

O serviço `tools/ci/streamworks-control-room.service` escuta exclusivamente em
`127.0.0.1:8472`. Seu `ExecStartPre` recusa inicialização se o modo não for
`required`, se não houver token, se houver placeholder ou se algum token tiver
menos de 32 caracteres. Em `/opt/streamworks/.env`, use:

```dotenv
IPTV_CATALOG_AUTH_MODE=required
IPTV_CATALOG_READ_TOKENS=<resultado de openssl rand -hex 32>
```

Mantenha o arquivo com modo `0600`. O Caddy publica sob `/catalog` apenas o
snapshot v1, o manifesto v2 e seus chunks; nenhum endpoint genérico `/api/*`
ou mutação é encaminhado. No Android, configure como endpoint base
`https://104-248-36-113.sslip.io/catalog` e informe o token por canal seguro.

Validação operacional mínima:

```bash
systemctl is-active streamworks-control-room caddy
ss -ltn | grep 8472
curl -o /dev/null -sS -w '%{http_code}\n' \
  https://104-248-36-113.sslip.io/catalog/api/catalog-v2/manifest
curl -o /dev/null -sS -w '%{http_code}\n' \
  -H "Authorization: Bearer $IPTV_CATALOG_READ_TOKENS" \
  https://104-248-36-113.sslip.io/catalog/api/catalog-v2/manifest
```

O listener deve ser somente loopback, a primeira requisição deve retornar
`401` e a segunda `200`. Não use `curl -v`, pois ele imprime o bearer token.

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
  e `preferences` (`GET`/`POST /api/preferences`). O padrão é os dois. O
  bearer de aparelho não autoriza nenhuma outra mutação nem a gestão de
  aparelhos, que continua exigindo o token de controle.
- O gateway publica `/catalog/api/preferences` só com `GET`/`POST`, corpo de
  até 1 MB e sem repassar `Cookie`, `X-IPTV-Control-Token` nem `Origin`.
- `IPTV_CATALOG_READ_TOKENS` continua valendo para leitura do catálogo; com
  modo `required` basta haver tokens globais **ou** aparelhos cadastrados.

No Android, informe o endpoint `https://<gateway>/catalog` e o token do
aparelho. O app sincroniza favoritos e recentes com o Hub (última escrita
vence pelo `updated_at`, como na PWA) depois de cada sincronização do catálogo
e 2 s após uma mudança local; `vod_progress` e campos desconhecidos do
documento são preservados. Um token só de catálogo recebe 401 em
`/api/preferences`: o app mostra o motivo e suspende novas tentativas até o
token ser trocado.
