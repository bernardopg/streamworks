# Operação do catálogo e snapshots

O catálogo é um banco SQLite local (`data/catalog.db`) que registra a origem,
identidade canônica, classificação, validação e observações de logo de cada
stream. Ele não é uma fonte pública de URLs nem substitui M3U/XMLTV enquanto o
modo estiver em `shadow`.

## Operação diária e consistência

`streamworks daily` cria um `run_id` UUID e executa descoberta, coleta, merge,
normalização, validação, perfis e dashboard no diretório temporário daquela
execução. Ao terminar com sucesso, ele:

1. grava um snapshot imutável em `playlists/snapshots/<run_id>/`;
2. calcula SHA-256 de cada artefato e grava `manifest.json`;
3. troca atomica e duravelmente `playlists/current.json`;
4. atualiza os arquivos legados em `playlists/current/` para clientes que
   ainda não entendem o ponteiro.

Consumidores que leem mais de um artefato devem resolver `current.json` e
conferir `manifest.json`; não devem combinar arquivos individuais de
`playlists/current/`. Uma falha antes da publicação preserva o snapshot e o
ponteiro anteriores.

O Control Room usa esse mesmo ponteiro e anexa ao payload de canais o `run_id`
e metadados opcionais do catálogo (classificação, confiança, validação e estado
da logo). A associação é feita no processo local por fingerprint HMAC; a API
não recebe nem retorna uma URL adicional ou referência secreta. Clientes que
não conhecem os campos continuam consumindo M3U normalmente.

No droplet, o cron deve chamar `streamworks cli daily` (não estágios isolados)
para que coleta, validação, catálogo e publicação pertençam ao mesmo `run_id`.
O launcher localizado em `/opt/streamworks/streamworks` detecta e reexecuta
automaticamente `/opt/streamworks/.venv/bin/python`; portanto os comandos
abaixo funcionam tanto com a virtualenv ativada quanto por chamada direta.
Uma instalação sem `data/catalog.db` ou `current.json` começa em modo seguro:
o primeiro `daily` cria o estado; exportação/cutover permanecem bloqueados até
que exista evidência suficiente.

## Comandos de diagnóstico

Todos os comandos retornam JSON e ocultam URLs, credenciais e tokens.

```bash
# estado, tamanho e contagem das tabelas locais
streamworks catalog-stats

# PRAGMA integrity_check do SQLite e integridade do ponteiro do snapshot
streamworks catalog-verify

# execuções recentes e o respectivo run_id
streamworks runs --limit 20

# simula a compactação; só VACUUM com confirmação explícita
streamworks catalog-compact
streamworks catalog-compact --apply

# cobertura e acessibilidade de logos declaradas (não altera elegibilidade)
streamworks logos
```

`logos` grava `data/reports/<data>/logo_report.json`. O relatório separa logo
declarada, acessível, inacessível e não testada, e agrega por fonte, grupo,
país, categoria, origem, MIME, extensão e faixa de tamanho. A etapa faz parte
do `daily` por padrão, reutiliza observações frescas, copia o estado cacheado
para o `run_id` atual e usa ETag/Last-Modified ao revalidar itens expirados.

## Privacidade, cache e retenção

`data/`, `playlists/`, `logs/` e snapshots são estado local e não entram no
Git. URLs com autenticação inline são sanitizadas em logs e relatórios; a chave
canônica não inclui a credencial e usa fingerprint local quando necessário.
Queries não são removidas genericamente, pois podem conter tokens de acesso.

O cache de validação (`data/validation_cache.db`) e as observações de logo têm
TTL configurável. A manutenção remove entradas expiradas no fluxo de validação;
`catalog-compact --apply` é a compactação manual do catálogo. Antes de copiar
o banco para suporte, remova o arquivo ou faça uma exportação explicitamente
sanitizada: ele pode conter referências locais a URLs privadas.

Para remover dados antigos, escolha uma política local de retenção para
`playlists/snapshots/`, `data/reports/`, `data/raw/` e `data/validated/`,
mantendo pelo menos o snapshot atualmente apontado. A remoção é deliberadamente
manual: a operação automática não apaga evidência nem o último estado bom.

## Modo sombra, candidato, active e rollback

Os únicos modos aceitos são `off`, `shadow`, `candidate` e `active`; um valor
inválido falha fechado. `shadow` é o padrão e `candidate` mantém a mesma coleta
de evidência, permitindo gerar uma saída isolada. `off` desliga somente a
coleta. Em todos eles, `playlists/current/` continua a saída legada de rollback
durante a release de compatibilidade.

O catálogo opera no schema v4; o exportador direto continua usando o contrato
estrutural introduzido no v3 para consultar proveniência, variantes e validações
no SQLite e reaplicar a escolha determinística do merge. O snapshot
normalizado é lido exclusivamente para reidratar cada URL por fingerprint HMAC
opaco; se uma referência não for encontrada, o comando falha sem escrever uma
playlist parcial. Títulos, atributos e extras M3U relevantes vêm do catálogo.

Runs históricos criados antes dos campos estruturais do schema v3 podem ser recuperados uma única vez
com `catalog-backfill-legacy-structure --run-id RUN_ID`. O comando persiste no
catálogo somente estrutura M3U saneada e referências internas; URLs continuam
efêmeras e são resolvidas no export. Quando os arquivos raw originais ainda
existem e pertencem ao run, `catalog-backfill-structure --run-id RUN_ID` é a
alternativa preferida.

```bash
streamworks catalog-export --run-id RUN_ID
streamworks catalog-compare --run-id RUN_ID
streamworks catalog-promote --run-id RUN_ID --required-runs 7
```

```bash
streamworks catalog-cutover-status --required-runs 7
```

A promoção só pode ser considerada quando o comando retornar `ready: true`
para sete execuções reais completas, cada uma com proveniência e resultados de
validação para o mesmo `run_id`. `catalog-compare` exige igualdade semântica de
fingerprints, títulos, atributos e extras M3U, sem incluir URLs no relatório.
Diferenças fora dessa regra bloqueiam a promoção.

`active` é uma troca explícita de ponteiro para consumidores opt-in. Ela exige:
gate 7/7, `catalog-verify` válido, candidato direto existente, comparação
aceita e `playlists/catalog-promotion.json` coerente com o SHA do candidato.

```bash
streamworks catalog-activate --run-id RUN_ID --required-runs 7
streamworks catalog-active-status
```

Depois de ativado, o modo passa a ser herdado do próprio ponteiro: sem
`IPTV_CATALOG_MODE` no ambiente, `catalog-active.json` com `mode: active`
faz o `daily` operar em active e, ao publicar um novo snapshot, avançar o
ponteiro automaticamente (`catalog-advance`: export direto, comparação,
promoção e ativação para o novo `run_id`). Uma recusa em qualquer gate
mantém o ponteiro anterior, degrada a coleta para shadow com aviso e nunca
desfaz a publicação legada; o watchdog alerta quando a evidência do modo
active está inválida. `IPTV_CATALOG_MODE` explícito continua vencendo para
rollback (`off`/`shadow`).

O ponteiro active guarda o anterior, portanto o rollback é atômico e não
apaga candidato, catálogo, snapshot ou saída legada:

```bash
streamworks catalog-rollback
```

O rollback de coleta durante a migração continua disponível:

```bash
IPTV_CATALOG_MODE=off streamworks daily
```

Isso desliga apenas a coleta do catálogo. Não apaga `catalog.db`, snapshots,
cache nem a playlist publicada. Se `catalog-verify` falhar, mantenha o
ponteiro atual, preserve os arquivos para diagnóstico e execute uma nova rotina
somente após corrigir a causa; não copie manualmente arquivos parciais para
`playlists/current/`.

## Procedimento de recuperação

1. Execute `catalog-verify` e guarde o JSON de saída.
2. Se o snapshot atual for válido, mantenha `current.json` inalterado e rode a
   rotina seguinte normalmente.
3. Se houver corrupção do banco, pare a coleta com `IPTV_CATALOG_MODE=off`,
   preserve `data/catalog.db` para análise e restaure somente um backup local
   conhecido. As playlists e snapshots continuam independentes do banco.
4. Se uma execução falhar, use o último snapshot íntegro; uma nova execução
   publica apenas depois de validar todos os hashes.
