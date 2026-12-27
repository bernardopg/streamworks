# Topologia da operação: manter os timers ou trocar por um runner

**Estado:** aceita em 2026-12-27. Tarefa
[AUD-40](../../.tasks/audit/AUD-40-minimal-topology.md).

A auditoria de 2026-12-10 contou mais de 30 peças móveis na operação e sugeriu
trocá-las por um processo permanente, com agenda, fila e lock internos, imagem
montada na máquina de cálculo e bot no host de publicação. Este documento
compara a sugestão com o que a operação virou depois.

## O que mudou desde a auditoria

A justificativa era que a dispersão causava os defeitos AUD-09 a AUD-13 e
AUD-33 a AUD-38. Nove desses onze foram corrigidos sem trocar a topologia:

| Defeito | Como foi resolvido |
| --- | --- |
| Conjunto publicado trocado em partes (AUD-09) | pacote por run, ponteiro por último |
| Ninguém avisa quando o cálculo cai (AUD-10) | o host mede a idade do que serve e avisa sozinho |
| Daily descartado por lock ocupado (AUD-11) | espera com prazo e relançamento pelo watchdog |
| Deploy a cada merge (AUD-12) | só quando o diff toca o que roda no host |
| Três versões de código no ar (AUD-13) | jobs e imagem saem da exportação do `main` |
| Estado velho em Operações, agenda em dobro, backup sobre o VOD, configuração em três camadas (AUD-33 a AUD-36) | corrigidos um a um |

Os dois abertos, custo do VOD (AUD-37) e conexões SSH (AUD-38), esperam só
medição.

## Peça por peça

### Runner permanente com agenda e fila: não fazer

O systemd já dá o que o runner teria de reimplementar: job perdido com a
máquina desligada roda ao religar (`Persistent=true`), log por job, reinício e
limite de recurso. A fila já existe (`pipeline-runner`), e um pedido feito no
Hub começou em 3,5 s em 2026-12-27. Um processo único juntaria as falhas: um
defeito na agenda pararia todos os jobs, e hoje para um.

### Imagem montada na máquina de cálculo: não fazer

| | 10 a 15/12 | 24 a 27/12 |
| --- | --- | --- |
| Implantações medidas | 61 | 30 |
| Do início do build até o contêiner saudável, mediana | 52 s | 30 s |
| Máximo | 212 s | 41 s |

Com as dependências numa camada anterior ao código, o build no host leva perto
de 8 s, e o resto é a troca do contêiner, que existiria do mesmo jeito. Levar a
imagem pronta trocaria esses 8 s pela transferência de 270 MB comprimidos, com
descompactação de 1 GB num host de 2 núcleos, a cada implantação.

Rever se uma mudança de dependência voltar a passar de 3 minutos no host.

### Implantação em timer e lock próprios: não fazer

O receio era a implantação atrasar a publicação. Com mediana de 34 s no total,
incluindo o build do Hub, e um ciclo que roda a cada 5 ou 15 minutos, isso não
aconteceu nas 30 implantações medidas.

### Bot no host de publicação: não fazer por enquanto

O bot lê log, fila, fontes e cofre, que ficam na máquina de cálculo, e quase
todo comando dele age sobre ela. No host ele responderia só o que o Hub já
mostra a qualquer hora: estado, último run e idade dos dados. O aviso de que o
cálculo parou já sai do host.

Rever se o dono sentir falta do bot com a máquina desligada; o caminho mais
curto é o próprio control-room responder a `/status`.

### Remover o que não roda mais: fazer

As ferramentas do droplet desativado continuavam no repositório, e o
`tools/ci/README.md` descrevia só ele. Saíram oito arquivos: `droplet.sh`,
`droplet.env.example`, `install_cron_remote.sh`, `sync_results.sh`, o
`Caddyfile` e as duas units do droplet, e `check_catalog_auth_env.py`. A
proteção desse último virou padrão do compose: sem `IPTV_CATALOG_AUTH_MODE`, o
control-room da stack exige token.

O cron do contêiner (`deploy/docker/streamworks.cron`) fica: é a agenda de quem
roda tudo numa máquina só, atrás de `--profile container-cron`.

## Consequência

A operação fica com os timers do systemd, uma imagem, uma fila e um lock. A
AUD-40 fecha com este documento e a limpeza. O dono condicionou a troca a ganho
de tempo, resultado e organização, e as medidas acima não mostram nenhum.
