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

# acessibilidade e assinatura XMLTV de todas as fontes EPG
streamworks epgs
```

`epgs` grava `data/reports/<data>/epg_report.json` sem persistir URLs,
credenciais ou erros brutos do downloader. O probe baixa somente o prefixo
necessário para reconhecer a raiz XMLTV, inclusive em guias gzip; a etapa faz
parte de cada `daily` e da validação exaustiva.

`logos` grava `data/reports/<data>/logo_report.json`. O relatório separa logo
declarada, acessível, inacessível e não testada, e agrega por fonte, grupo,
país, categoria, origem, MIME, extensão e faixa de tamanho. A etapa faz parte
do `daily` por padrão e trabalha sobre `functional.m3u`, evitando baixar logos
de streams já rejeitados. Ela reutiliza observações frescas, copia o estado
cacheado para o `run_id` atual, usa ETag/Last-Modified ao revalidar itens
expirados e só aceita payload cuja assinatura corresponda a uma imagem real.
A execução manual aceita `--input` quando for necessário auditar outro recorte.

## Cobertura de fontes, discovery, EPG e logos

A configuração versionada mantém fontes diretas e seeds separadas. Índices
amplos (`iptv-org`, Free-TV e IPTV Nexus) aumentam cobertura; recortes menores
(TDTChannels, M3UPT e iptv-ungeoblocked) preservam proveniência e variantes de
origens independentes. Discovery só promove candidatos que ainda passam pelo
fetch, normalize e probe local. Falha temporária ou resultado vazio conserva o
último inventário descoberto utilizável.

EPGs não tornam streams elegíveis: são metadados de saída. M3UPT e TDTChannels
complementam os guias brasileiro, português e global existentes. Logos seguem
a mesma separação: a URL declarada tem prioridade; entradas funcionais sem logo
podem usar somente caminhos realmente presentes na árvore versionada de
`tv-logo/tv-logos`, fixados pelo SHA observado e validados pela assinatura da
imagem antes da adoção.

## Privacidade, cache e retenção

`data/`, `playlists/`, `logs/` e snapshots são estado local e não entram no
Git. URLs com autenticação inline são sanitizadas em logs e relatórios; a chave
canônica não inclui a credencial e usa fingerprint local quando necessário.
Queries não são removidas genericamente, pois podem conter tokens de acesso.

O cache de validação (`data/validation_cache.db`) e as observações de logo têm
TTL configurável. A full-validation semanal recria o cache, desativa backoff de
fontes e heurísticas que pulam streams, testa todos os endpoints HTTP e encaminha
os vivos ao ffmpeg. Cada decoder roda com memória, alocação, buffers e threads
limitados, evitando que mídia malformada acione o OOM killer. Antes de considerar
a publicação concluída, um gate cruza fontes, EPGs, merge, normalização, streams,
perfis, logos e todos os hashes do snapshot; inconsistência causa rollback
atômico para a geração anterior.

A manutenção remove entradas expiradas no fluxo de validação;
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

O catálogo opera no schema v5. A migração v4→v5 deduplica os cinco campos
textuais de origem em `origin_payloads` e mantém o contrato anterior pela view
`stream_origins_full`; o exportador direto continua consultando proveniência,
variantes e validações no SQLite e reaplicando a escolha determinística do merge.
O snapshot normalizado é lido exclusivamente para reidratar cada URL por
fingerprint HMAC opaco; se uma referência não for encontrada, o comando falha
sem escrever uma playlist parcial. Títulos, atributos e extras M3U relevantes
vêm do catálogo.

Em produção, faça a migração somente com o pipeline parado e sob o lock
exclusivo, na janela operacional de 18:00–20:00. Confira espaço livre, preserve
uma cópia do `catalog.db`, execute `catalog-verify` após a migração e remova a
cópia somente depois da verificação bem-sucedida, antes de liberar o pipeline.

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

## Catálogo móvel com orçamento fixo

O catálogo que o app Android baixa (`/api/catalog-snapshot` e
`/api/catalog-v2/*`) é um recorte do catálogo publicado, com tamanho garantido
na montagem pelo control-room:

- **prateleiras nomeadas** (Esportes, Notícias, Filmes e Séries etc.):
  entram completas;
- **fontes por canal:** uma por edição e qualidade (duas na que abre, para a
  queda automática), completadas até `IPTV_MOBILE_CATALOG_MAX_VARIANTS`
  (padrão 4) e nunca mais que 16, mais a principal. Canais FAST chegavam a
  504 variantes, de cerca de 1 KB cada;
- **prateleira "todos"** (os canais sem categoria): entra em ordem de
  qualidade até fechar `IPTV_MOBILE_CATALOG_BUDGET_MIB` (padrão 40). A ordem
  vem primeiro do número de fontes, saturado em 2 (ter reserva conta), depois
  da qualidade, depois de ter logo, e a chave desempata.

O catálogo integral continua em `/api/channel-groups`, que o Hub usa. O
resumo do corte vai em `mobile_budget` na resposta v1, e `channelCount`
passa a contar os canais que o app recebe.

Motivo: em 2026-12-05 o daily publicou 134 mil canais e o snapshot móvel foi
a 144 MiB, sendo 134 MiB só em "todos". O app recusou o catálogo inteiro
(teto de 64 MiB), e a caixa de TV de 1 GB já caía por falta de memória com
60 MB. Com o orçamento, o mesmo run vira 41 MiB: as prateleiras nomeadas
completas e 17,6 mil de 78 mil grupos em "todos", todos com duas fontes ou
mais e logo.

Passo seguinte, se o catálogo seguir crescendo: o app baixar "todos" sob
demanda, por página (os chunks v2 já são paginados), e buscar no servidor.

## Um card por canal

Desde 2026-12-08 o card é o canal, não o canal num país. "ESPN 2" do Brasil,
da Argentina, sem país e o feed latino-americano (ESPN 2 Latin America, Sur,
Centro) formam um card só; o país virou a **edição** de cada fonte
(`variants[].country`, e `countries` no card). O card abre na edição
brasileira, depois na sem país, na América Latina e nas outras; o player
escolhe edição e qualidade em vez de "Fonte 1…40".

O mesmo agrupamento tira do nome o que o provedor pendura: código no fim
(`3 ESPN 2._a0u 2`), a posição na lista que vem junto com ele, o carimbo
`-IXP` e a qualidade colada no número (`ESPN 5HD`). As famílias padronizadas
(ESPN, SporTV, Premiere…) usam a logo oficial em todas as edições; nas
outras, a família adota o provedor de logo que cobre mais cards dela, sem
inventar logo para quem não tem.

Na prateleira Esportes do run de 2026-12-08, os cards com ESPN no nome caíram
de 44 para 11, e a prateleira de 705 para 578 cards. O filtro de país acha o card
por qualquer edição dele.

## Rollback da geração servida aos clientes

`catalog-rollback` desfaz a troca de modo do catálogo. Ele **não** muda o que
Web, Electron e Android baixam: essa geração vem do snapshot apontado por
`playlists/current.json`, e o servidor deriva dela tanto `/api/catalog-snapshot`
(v1) quanto o manifesto e os chunks de `/api/catalog-v2/*`. Para voltar os
clientes a uma geração anterior sem reexecutar o pipeline:

```bash
streamworks snapshot-rollback                       # dry-run: mostra o alvo
streamworks snapshot-rollback --apply               # anterior íntegro mais recente
streamworks snapshot-rollback --run-id RUN_ID --apply
```

O comando recalcula o SHA-256 de cada arquivo listado no `manifest.json` do
snapshot alvo e só então escreve o ponteiro, de forma atômica. Um snapshot
truncado, editado ou sem manifesto é recusado com o ponteiro público intacto;
sem `--run-id`, snapshots corrompidos são pulados em vez de escolhidos. O novo
ponteiro registra `previous_run_id`, que `snapshots-prune` já trata como
protegido — a geração de onde você saiu continua disponível para roll forward.

Roll forward é o mesmo comando com o `run_id` anterior. Quem decide é quem
opera a release; a evidência a anexar é o JSON de saída dos dois comandos e o
`run_id` do manifesto v2 antes e depois.

Limites conhecidos:

- O `daily` seguinte publica um snapshot novo e reassume o ponteiro. Um
  rollback só sobrevive à próxima execução se a causa for corrigida ou o cron
  for pausado.
- As gerações v2 são derivadas em memória, com no máximo duas por processo.
  Depois do rollback, um cliente que estava baixando chunks da geração antiga
  refaz o download a partir do manifesto novo; reinício do serviço tem o mesmo
  efeito. O cache anterior do Android só é substituído após validar contrato,
  `run_id`, tamanho e hash, então nenhuma dessas transições destrói catálogo
  válido no aparelho.
- Clientes com `If-None-Match` recebem `200` com o manifesto revertido em vez
  de `304`, porque o ETag acompanha o `run_id`.
- `catalog-active.json` e `catalog-promotion.json` continuam apontando para o
  run mais novo: o rollback da geração servida é independente do modo do
  catálogo. `catalog-verify` permanece válido porque o ponteiro reescrito
  carrega o manifesto do snapshot alvo, e `catalog-active-status` avalia o run
  do próprio ponteiro active, não o de `current.json`.

### Ensaio de 2026-08-03

Primeiro ensaio contra os 11 snapshots reais do droplet, com o ponteiro público
isolado em `/tmp/drill` (o daily estava em execução, então a geração servida não
foi tocada):

| Passo | Resultado |
| --- | --- |
| Dry-run | escolheu o snapshot anterior íntegro, 38 arquivos verificados, 1,96 s |
| Rollback | ponteiro trocado com `previous_run_id` gravado, 1,17 s |
| Roll forward | geração original restaurada por `--run-id`, 1,35 s |
| `--run-id` inexistente | recusado com `FileNotFoundError`, ponteiro intacto |

Verificar 38 artefatos de um snapshot real custa cerca de 2 s, então o tempo de
recuperação é dominado por quem decide, não pelo comando.

Depois, com o daily encerrado (2h32m, run `a5d40add`), o ensaio foi repetido
sobre a geração realmente servida:

| Passo | Resultado |
| --- | --- |
| Baseline | manifesto v2 servia `a5d40add` com 59 chunks |
| Rollback | `snapshot-rollback --apply` voltou para `e68e48e3`; manifesto público refletiu a troca em 28 s |
| Roll forward | `--run-id a5d40add --apply` restaurou a geração corrente em 26 s |
| Depois | manifesto em `200` com 0,52–0,56 s, serviços ativos, `previous_run_id` preservado |

Tempo máximo de recuperação observado: **menos de um minuto**, decisão à parte.

Durante a janela de troca, algumas requisições ao manifesto não responderam em
20 s. A causa é conhecida: mudar o ponteiro invalida o cache do servidor, e a
próxima requisição reprocessa a playlist inteira segurando o lock do store
antes de rederivar os chunks v2. Trate a troca como uma indisponibilidade curta
do catálogo remoto, não como uma operação transparente — o cliente Android
mantém o cache anterior enquanto isso.

## Canário observado da geração publicada

Web, Electron e Android não têm rollout por porcentagem: cada cliente
sincroniza quando abre, então a exposição cresce com o tempo. `release-canary`
escalona esse tempo e decide com os mesmos SLOs do `diagnostics-report`:

```bash
streamworks release-canary                              # 5, 15 e 30 minutos
streamworks release-canary --stages 10,30 --min-events 50
streamworks release-canary --auto-rollback --save canario.json
```

A cada parada o diagnóstico é remontado desde o início do canário. SLO violado
pausa a promoção na hora e o comando sai com código 2; com `--auto-rollback` o
ponteiro volta para o snapshot anterior íntegro antes de sair, pelo mesmo
caminho verificado do `snapshot-rollback`.

Amostra abaixo de `--min-events` também pausa: SLO sem amostra nunca reprova, e
um canário sem tráfego só provaria que ninguém sincronizou. Aperte um limite
específico da janela com `IPTV_SLO_<NOME>` — por exemplo
`IPTV_SLO_API_LATENCY_MS_P95=800 streamworks release-canary`.

### Downgrade dos clientes (ensaio de 2026-08-04)

| Cliente | Procedimento | Resultado |
| --- | --- | --- |
| Hub Linux | executar o AppImage da versão anterior (`tools/smoke_linux_package.sh`) | 1.2.0 subiu o backend portátil e respondeu `/api/state` |
| Android | `adb install -r -d` do APK anterior sobre o atual | 1.2.1 → 1.2.0 aceito sem desinstalar; `MainActivity` retomada em 1,3 s, sem `AndroidRuntime` no logcat |

O AppImage é autocontido, então voltar de versão é trocar o arquivo executado;
nenhuma migração de perfil é necessária. No Android o `-d` foi aceito e os
dados do app sobreviveram ao downgrade — se uma versão futura recusar,
desinstalar e reinstalar refaz o pareamento, e o catálogo é rebaixado sozinho
no primeiro sync, porque o cliente só substitui o cache após validar contrato,
`run_id`, tamanho e hash.

## Procedimento de recuperação

1. Execute `catalog-verify` e guarde o JSON de saída.
2. Se o snapshot atual for válido, mantenha `current.json` inalterado e rode a
   rotina seguinte normalmente.
3. Se houver corrupção do banco, pare a coleta com `IPTV_CATALOG_MODE=off`,
   preserve `data/catalog.db` para análise e restaure somente um backup local
   conhecido. As playlists e snapshots continuam independentes do banco.
4. Se uma execução falhar, use o último snapshot íntegro; uma nova execução
   publica apenas depois de validar todos os hashes.
