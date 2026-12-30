# Benchmarks do app Android: linha de base e antes/depois por tarefa

Registro das medições em aparelho físico. O método e o fluxo estão em
[android-delivery.md](android-delivery.md); as metas, em
[android-tv-plan.md](android-tv-plan.md) ("Desempenho e memória") e
[android-design.md](android-design.md). Cada tarefa fechada do M4 acrescenta
uma seção aqui.

## Aparelhos

| Papel | Aparelho | Sistema | Limites |
| --- | --- | --- | --- |
| TV de referência | Caixa RK3229, 4× Cortex-A7, 1 GB, Mali-400 (GLES 2.0), 1280×720 a 160 dpi | Android 7.1.2 (API 25), sem Google Play Services | Pior caso de desempenho |
| Celular de referência | Moto G7, 4 GB | Android 15 (API 35) | Ainda sem medição |

## 2026-12-13 — linha de base da caixa na release 1.24.0

Build release 1.24.0 (`versionCode` 54, SHA `9005cb6`), compilado em modo
`speed`, modo conectado, painel de aparelhos fechado, ADB por USB. Três
aberturas a frio por cenário; os valores são o intervalo das três.

### Catálogo completo contra recorte do Brasil

O mesmo build foi medido com o catálogo completo e com um recorte do cache
local que mantém só os cards com edição do Brasil. O recorte foi feito no
arquivo de cache do app, fora do produto; o catálogo completo foi
restaurado depois (md5 igual).

| Métrica | Completo | Só Brasil | Diferença |
| --- | --- | --- | --- |
| Cards / fontes | 22.275 / 49.399 | 1.288 / 1.958 | −94% |
| `catalog.json` no disco | 39 MB | 2,5 MB | −94% |
| PSS na tela inicial | 142–144 MB | 50 MB | −65% |
| Heap Java | 105 MB | 15 MB | −85% |
| PSS depois de navegar | 142–143 MB | 51 MB | −64% |
| Da tela inicial ao catálogo inteiro | 10,4–10,7 s | 1,3 s | −88% |
| Abertura a frio (`am start -W`) | 1,86–1,92 s | 1,16–1,85 s | dentro do ruído |
| Quadro p50 | 19–20 ms | 20 ms | igual |
| Quadro p90 | 24–25 ms | 24–25 ms | igual |
| Quadro p95 | 27–40 ms | 25–32 ms | dentro do ruído |

![Barras: catálogo completo contra recorte do Brasil](../assets/android-bench/2026-12-13/completo-vs-brasil.svg)

Leitura:

- **Memória e carga dependem do tamanho do catálogo.** O app guarda todos os
  cards no heap; 105 dos 143 MB de PSS são heap Java.
- **A fluidez não depende.** Tempo de quadro igual nos dois cenários: o
  gargalo é o desenho da tela inicial.
- A meta de PSS (≤ 200 MB) e a de p90 (≤ 33 ms) estão cumpridas. A de
  abertura a frio (≤ 1,5 s) não está.

### Disco do app

| Item | Tamanho |
| --- | --- |
| `files/catalog-v2-chunks` | 113 MB |
| `files/catalog.json` | 39 MB |
| `files/catalog-home.json` | 0,4 MB |
| Dados do app, total | 194 MB |

Os chunks ocupam quase três vezes o catálogo: a poda só age acima de 256
arquivos e chunks de runs antigos ficam
([ATV-15](../../.tasks/android/ATV-15-catalog-cache-hygiene.md)).

### Telas

| Tela inicial | Fileiras | Ficha do canal |
| --- | --- | --- |
| ![Tela inicial na TV](../assets/android-bench/2026-12-13/tv-inicio.png) | ![Fileiras com foco](../assets/android-bench/2026-12-13/tv-fileiras.png) | ![Ficha do canal](../assets/android-bench/2026-12-13/tv-ficha.png) |

### Pontos de falha

| # | Achado | Evidência | Destino |
| --- | --- | --- | --- |
| 1 | Catálogo inteiro no heap | 105 MB de heap Java com 22 mil cards | [ATV-14](../../.tasks/android/ATV-14-country-scope-catalog.md), [CAT-02](../../.tasks/catalog/CAT-02-android-index.md), [AUD-15](../../.tasks/audit/AUD-15-android-catalog-in-heap.md) |
| 2 | 10 s entre a tela inicial e o catálogo inteiro | Diagnóstico: `home_slice_loaded` → `cache_loaded` | os mesmos do item 1 |
| 3 | Chunks antigos nunca são apagados | 113 MB em `catalog-v2-chunks` | [ATV-15](../../.tasks/android/ATV-15-catalog-cache-hygiene.md) |
| 4 | Fallback v1 em memória quando o cache local falha e o manifesto responde 304 | Leitura do código; não reproduzido | [ATV-15](../../.tasks/android/ATV-15-catalog-cache-hygiene.md) |
| 5 | Tela inicial da TV é a do celular: menu, chips, folha inferior | Capturas | [ATV-05](../../.tasks/android/ATV-05-tv-home.md) |
| 6 | "Continue assistindo" repete o mesmo canal em três cards | Captura da tela inicial | [ATV-16](../../.tasks/android/ATV-16-tv-home-defects.md) |
| 7 | Cabeçalho com contagem de canais e fontes | Captura da tela inicial | [ATV-16](../../.tasks/android/ATV-16-tv-home-defects.md) |
| 8 | Placa magenta em card sem logo | Captura da tela inicial | [ATV-16](../../.tasks/android/ATV-16-tv-home-defects.md), [UX-03](../../.tasks/android/UX-03-generated-channel-art.md) |
| 9 | Card diz "4 fontes", ficha mostra uma qualidade | Captura da ficha | [ATV-16](../../.tasks/android/ATV-16-tv-home-defects.md) |
| 10 | Player sem buffers próprios, sem limite de resolução, sem registro do decodificador | Leitura do código | [ATV-08](../../.tasks/android/ATV-08-weak-hw-playback.md) |
| 11 | Sem programação nos cards nem destino "Ao vivo" | Capturas | [ATV-17](../../.tasks/android/ATV-17-hub-parity-live-home.md) |

### Melhorias possíveis

- Baseline Profile ([UX-10](../../.tasks/android/UX-10-baseline-profile-perf.md)):
  a abertura a frio está 0,4 s acima da meta.
- Remover `androidx.leanback`, que não é usado
  ([ATV-09](../../.tasks/android/ATV-09-perf-memory-1gb.md)).
- Recomposição da tela inicial por tecla: p50 de 19 ms não chega a 60
  quadros por segundo.

### Limites desta medição

- A sequência de teclas rendeu ~40 quadros por rodada. Os 61–92% de quadros
  lentos do `gfxinfo` servem para comparar cenários, não como número
  absoluto. A bancada versionada
  ([ATV-13](../../.tasks/android/ATV-13-box-bench-harness.md)) repete a
  sequência até passar de 300 quadros.
- O recorte do Brasil é por país do card. A playlist do país também leva
  canais sem país de listas brasileiras, então o recorte real fica entre os
  dois cenários.
- Nenhuma reprodução de vídeo foi medida.
- O Moto G7 não foi medido.

## 2026-12-13 — ATV-13: bancada versionada e trava da caixa

[ATV-13](../../.tasks/android/ATV-13-box-bench-harness.md). Não muda o app:
entrega `tools/android_bench.sh`, `tools/android_bench_report.py` e a trava
por aparelho de `tools/android_device.sh`. As medições deste documento
passam a sair desses scripts. Release 1.24.0 instalada (APK sha256
`ad2bebf6d6ca…`), checkout `7781042` com a tarefa ainda não commitada.

### Repetibilidade

Duas execuções seguidas no mesmo build, três rodadas cada
([atv13-a.json](../assets/android-bench/2026-12-13-atv-13/atv13-a.json),
[atv13-b.json](../assets/android-bench/2026-12-13-atv-13/atv13-b.json)):

| Métrica | Execução A | Execução B | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,81 (1,81–1,83) | 1,82 (1,81–1,85) | +0,3% |
| Carga do catálogo (s) | 10,8 | 10,6 | −2,3% |
| PSS na tela inicial (MB) | 139 (138–141) | 139 (139–140) | +0,1% |
| Heap Java (MB) | 103 | 102 | −0,3% |
| PSS depois de navegar (MB) | 146 | 146 | −0,1% |
| Dados do app (MB) | 151 | 151 | 0% |
| Quadros lentos (%) | 100,0 | 99,0 | −1,0 |
| Quadro p50 (ms) | 27 | 27 | 0 |
| Quadro p90 (ms) | 32 | 32 | 0 |
| Quadro p95 (ms) | 36 | 36 | 0 |
| Quadro p99 (ms) | 57 | 57 | 0 |
| Quadros medidos | 306 | 301 | — |

![Barras: duas execuções da bancada no mesmo build](../assets/android-bench/2026-12-13-atv-13/repetibilidade.svg)

Dentro da margem: memória ±5% e tempo de quadro ±2 ms. MB aqui é 1024 kB; a
tabela de 2026-12-13 usou 1000.

### Linha de base nova de fluidez

A bancada manda a sequência de teclas num comando só, e a medição manual de
2026-12-13 mandava tecla por tecla. Com as teclas chegando mais rápido, o
tempo de quadro medido é maior:

| Método | p50 | p90 | p95 | Quadros lentos |
| --- | --- | --- | --- | --- |
| Tecla por tecla (2026-12-13 e primeira rodada da bancada) | 19–20 ms | 22–25 ms | 23–40 ms | 61–80% |
| Sequência num comando (bancada, daqui em diante) | 27 ms | 32 ms | 36 ms | 99–100% |

A comparação antes/depois das próximas tarefas usa a segunda linha. Por ela,
o p90 fica a 1 ms da meta de 33 ms, e praticamente todo quadro passa de
16 ms quando o foco anda rápido.

### Trava

Com a bancada rodando na caixa, uma segunda bancada e um `keys tv down`
saíram com exit 4, nomeando o pid do dono, sem mandar nada ao aparelho.

### Pontos de falha encontrados

| # | Achado | Quem achou | Resolução |
| --- | --- | --- | --- |
| 1 | SIGKILL no dono liberava a trava com a bancada ainda mandando teclas | Revisor e QA | Quem trabalha segura o descritor da trava; teste de regressão |
| 2 | Variáveis de ambiente forjadas rodavam a bancada sem trava | Revisor e QA | A posse se prova pelo descritor herdado |
| 3 | Diretório da trava caía em `/tmp` sem aviso | Revisor e QA | `XDG_RUNTIME_DIR`, `/run/user/<uid>` ou erro |
| 4 | Arquivo do dono guardava a linha de comando (podia levar uma URL) | Revisor | Guarda só pid, início e nome do programa |
| 5 | `su -c` recebia o comando partido em argumentos | Revisor | Uma string só; teste do caminho `su` |
| 6 | `report.html` apontava capturas fora do diretório de saída | QA | O relatório copia as capturas para `antes/` e `depois/` |
| 7 | Métrica ausente no depois não contava como falha | Revisor | Seção "Sem medição no depois"; exit 5 da bancada sem medição |
| 8 | `flock -w 0.3` inválido no locale pt_BR | Testador, na caixa | `LC_ALL=C`; teste de regressão |
| 9 | Android 7 sem `sha256sum` | Testador, na caixa | Hash calculado na máquina depois do `adb pull` |
| 10 | `Displayed` e `Fully drawn` não aparecem no logcat da caixa | Testador, na caixa | A ROM não grava INFO do `ActivityManager`; ficam `null` |

### Melhorias possíveis

- Modo de reprodução (`--play`): foi para a
  [ATV-08](../../.tasks/android/ATV-08-weak-hw-playback.md).
- Capturas de busca, player e configurações ainda são manuais.
- A trava vale por apelido de alvo, não por serial, e `adb` cru fora de
  `lock <alvo> --` passa por fora dela.

### Não verificado

- A bancada no Moto G7 e no emulador.
- `Displayed` e `Fully drawn` em aparelho que grava essas linhas.

## 2026-12-13 — ATV-15: cache do catálogo no aparelho

[ATV-15](../../.tasks/android/ATV-15-catalog-cache-hygiene.md). O cliente
passa a apagar os chunks que não são do run atual, só manda o ETag do
manifesto junto do snapshot que ele descreve, só tenta o contrato v1 quando o
servidor não oferece o v2, e lê o v1 em stream. Antes: release 1.24.0
publicada (`ad2bebf6d6ca…`). Depois: release compilada deste ramo.

### Antes e depois

Relatório da bancada, três rodadas de cada lado
([antes.json](../assets/android-bench/2026-12-13-atv-15/antes.json),
[depois.json](../assets/android-bench/2026-12-13-atv-15/depois.json),
[relatório completo](../assets/android-bench/2026-12-13-atv-15/report.md)):

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Dados do app (MB) | 150,9 | 79,6 | −71,4 (−47%) |
| `catalog-v2-chunks` | 115 MB, 256 arquivos | 42 MB, 94 arquivos | −63% |
| Abertura a frio (s) | 1,82 | 1,88 | +3,0% |
| Carga do catálogo (s) | 10,6 | 11,0 | +4,4% |
| PSS na tela inicial (MB) | 139 | 140 | +0,8% |
| Heap Java (MB) | 102 | 102 | 0% |
| Heap nativo (MB) | 6,81 (6,43–7,23) | 7,70 (6,75–7,74) | +13% |
| Quadro p50 (ms) | 27 | 27 | 0 |
| Quadro p90 (ms) | 32 | 34 (32–34) | +2 |
| Quadro p95 (ms) | 36 | 36 | 0 |

![Barras: antes e depois da ATV-15](../assets/android-bench/2026-12-13-atv-15/chart.svg)

O ganho é de disco. Memória, abertura e fluidez ficam dentro da margem, como
esperado: a tarefa não muda o que fica na memória. O relatório marcou o heap
nativo como regressão (+0,9 MB); as faixas das rodadas se sobrepõem e, na
repetibilidade da ATV-13, o mesmo build variou de 4,8 a 7,8 MB. É ruído da
métrica, não efeito da mudança.

A tela não muda nesta tarefa; as capturas de antes e depois estão no
[relatório](../assets/android-bench/2026-12-13-atv-15/report.md).

### Roteiro na caixa

| Passo | Esperado | Observado |
| --- | --- | --- |
| Primeira abertura do build novo | Poda dos chunks antigos, sem baixar chunk | `chunk_cache_pruned` com 162 arquivos e 74,5 MB; ETag regravado em duas linhas; catálogo remontado dos chunks em 76 s, uma vez só |
| Duas aberturas seguidas | 304, sem regravar `catalog.json` | Mesmo `mtime` nas duas; resposta em 0,3 s depois do cache |
| `catalog.json` truncado pela metade, sem recorte da tela inicial | Catálogo de volta, sem v1 e sem OOM | `cache_load_failed`, catálogo com 47.255 canais 71 s depois, nenhum evento do v1, nenhum crash; pico de heap Java de 117 MB e PSS de 158 MB |

### Pontos de falha encontrados

| # | Achado | Quem achou | Resolução |
| --- | --- | --- | --- |
| 1 | Com o v2 falhando por outro motivo, o v1 era pedido e a tela culpava o "formato antigo" | Revisor e QA | v1 só quando o manifesto responde 404, 406, 501 ou 503 |
| 2 | O teto de memória da primeira versão desligava o v1 para o catálogo real em quase todo aparelho, e ainda podia estourar perto do limite | Revisor | Leitura do v1 em stream, com limite de bytes; sem teto por memória |
| 3 | Falha ao gravar o ETag descartava um v2 já validado e pulava a poda | Revisor e QA | Poda primeiro; a gravação do ETag não derruba a sincronização |
| 4 | Um 304 devolvia o snapshot em memória sem conferir o run | Revisor | O 304 só vale para o run do ETag enviado |
| 5 | `run_id` como `../x` gerava pedido fora de `chunks/` | QA | `run_id` validado antes de montar qualquer URL |
| 6 | `.tmp` de uma sessão morta ficava se o relógio da caixa estivesse errado | Revisor e QA | A poda apaga todo `.tmp` |

### Melhorias possíveis

- Durante a sincronização de um run novo o disco guarda dois runs.
- `catalog.json` (38 MB) ainda duplica os chunks:
  [AUD-15](../../.tasks/audit/AUD-15-android-catalog-in-heap.md) ou
  [CAT-02](../../.tasks/catalog/CAT-02-android-index.md).
- Remontar o catálogo dos chunks leva 71 a 76 s na caixa.
- A margem de ±5% da bancada é apertada para o heap nativo; usar a faixa das
  rodadas no lugar da mediana.

### Não verificado

- O OOM do caminho antigo nunca foi reproduzido em aparelho; foi lido no
  código.
- Três runs seguidos na caixa e sincronização interrompida no meio: só nos
  testes da JVM.
- O Moto G7.

## 2026-12-14 — ATV-14: catálogo com escopo de país

[ATV-14](../../.tasks/android/ATV-14-country-scope-catalog.md). O servidor
passa a entregar o catálogo só com os cards de um país
(`/api/catalog-v2/manifest?country=BR`) e o app ganha a opção "Catálogo"
(Brasil ou Todos os países), com Brasil por padrão na TV de 1 GB. Mesmo
build nos dois lados (release do ramo da tarefa); muda só a opção.

| Métrica | Todos os países | Brasil | Diferença |
| --- | --- | --- | --- |
| Canais | 47.255 | 2.454 | −95% |
| PSS na tela inicial (MB) | 138,8 | 47,3 | −66% |
| Heap Java (MB) | 102,7 | 14,3 | −86% |
| PSS depois de navegar (MB) | 146,7 | 51,5 | −65% |
| Carga do catálogo (s) | 10,59 | 0,74 | −93% |
| Dados do app (MB) | 79,4 | 4,7 | −94% |
| Abertura a frio (s) | 1,84 | 1,82 | −1,2% |
| Quadro p50 (ms) | 27 | 27 | 0 |
| Quadro p90 (ms) | 32 (32–34) | 34 | +2 |
| Quadro p95 (ms) | 36 (34–38) | 38 | +2 |

![Barras: todos os países contra Brasil](../assets/android-bench/2026-12-14-atv-14/chart.svg)

Metas da tarefa cumpridas: PSS ≤ 70 MB e catálogo inteiro em ≤ 3 s. A
fluidez não muda, como na medição manual de 2026-12-13: o tempo de quadro
vem do desenho da tela. JSON e capturas:
[antes](../assets/android-bench/2026-12-14-atv-14/antes.json),
[depois](../assets/android-bench/2026-12-14-atv-14/depois.json),
[relatório](../assets/android-bench/2026-12-14-atv-14/report.md).

Sem regressão com "Todos os países": contra a release da ATV-15, PSS 139
contra 140 MB, carga 10,6 contra 11,0 s, p50 27 e 27 ms.

### Roteiro na caixa

| Passo | Observado |
| --- | --- |
| Atualização com o servidor antigo | Pediu o recorte, recebeu o catálogo inteiro uma vez; depois 304 em 0,35 s |
| Painel "Catálogo" pelo controle | Alcançável, foco visível, OK troca e mostra o progresso, voltar fecha |
| Primeira abertura com o servidor novo | Recorte baixado, 92 arquivos e 43 MB do catálogo inteiro apagados |
| Aberturas seguintes | 304 em 0,7 s |

### Pontos de falha encontrados

| # | Achado | Quem achou | Resolução |
| --- | --- | --- | --- |
| 1 | Qualquer código de país forçava uma montagem completa no servidor | Revisor e QA | País sem card responde 404 sem montar |
| 2 | Recorte vazio aparecia como "Servidor indisponível" | Revisor e QA | O app usa o catálogo inteiro uma vez e avisa |
| 3 | O painel dizia "Em uso: Brasil" com o catálogo inteiro na tela | Revisor e QA | "Em uso" segue o catálogo da tela; "Escolhida" segue a preferência |
| 4 | Ordem e país das fontes errados em recorte de outro país | Revisor | Fontes do país primeiro, depois as sem país |
| 5 | "Buscar em todos os países" ficava depois de todos os resultados | Revisor e QA | Logo abaixo da contagem |
| 6 | Primeiro pedido depois de uma publicação estourou os 12 s do app | Testador, na caixa | Aberto: montar o recorte na publicação (CAT-06) |

### Não verificado

- "Buscar em todos os países" pelo controle na caixa.
- O Moto G7.
- Favoritos e recentes de canais de fora do Brasil depois da troca para o
  recorte.

## 2026-12-14 — ATV-16: defeitos da tela inicial da TV

[ATV-16](../../.tasks/android/ATV-16-tv-home-defects.md). "Continue
assistindo" passa a mostrar um card por canal; o cabeçalho da TV perde a
linha de contagem (que foi para Conexões); o card sem logo na TV ganha placa
neutra; e a ficha lista as fontes do card, com a mesma conta do selo. Antes:
release do ramo da ATV-14. Depois: release deste ramo. Os dois com o recorte
do Brasil.

| Antes | Depois |
| --- | --- |
| ![Tela inicial, antes](../assets/android-bench/2026-12-14-atv-16/antes/home.png) | ![Tela inicial, depois](../assets/android-bench/2026-12-14-atv-16/depois/home.png) |
| ![Ficha, antes](../assets/android-bench/2026-12-14-atv-16/antes/detail.png) | ![Ficha com fontes, depois](../assets/android-bench/2026-12-14-atv-16/depois/ficha-fontes.png) |

A captura de 2026-12-13 (no topo deste documento) mostra o estado anterior
com o catálogo completo: três cards de ESPN e placas magenta.

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| PSS na tela inicial (MB) | 47,3 | 48,7 (48,3–51,5) | +2,8% |
| Heap Java (MB) | 14,3 | 14,4 | +0,6% |
| Heap nativo (MB) | 4,43 | 5,39 (5,01–5,73) | +22% |
| PSS depois de navegar (MB) | 51,5 | 52,8 | +2,4% |
| Carga do catálogo (s) | 0,74 | 0,72 | −1,6% |
| Abertura a frio (s) | 1,82 | 1,81 | −0,6% |
| Quadro p50 (ms) | 27 | 27 | 0 |
| Quadro p90 (ms) | 34 | 32 | −2 |
| Quadro p95 (ms) | 38 | 34 | −4 |
| Quadro p99 (ms) | 57 | 40 (40–57) | −17 |

![Barras: antes e depois da ATV-16](../assets/android-bench/2026-12-14-atv-16/chart.svg)

Fluidez e memória dentro da margem, com cerca de 1 MB a mais de PSS. O
relatório marcou o heap nativo (+1 MB); é a métrica que mais oscila na caixa
(4,5 a 7,7 MB no mesmo build), mas aqui as faixas não se sobrepõem, então
fica anotado para a próxima medição.
[Relatório](../assets/android-bench/2026-12-14-atv-16/report.md).

### Roteiro na caixa

| Passo | Observado |
| --- | --- |
| Cabeçalho | Só menu, marca e ações |
| Baixo, baixo | Foco no primeiro card de "Continue assistindo"; um card por canal |
| OK em card com "6 fontes" | Ficha com foco em "Assistir agora"; cabeçalho com 6 fontes |
| Baixo nas linhas | Foco visível, lista rola, linha focada inteira |
| Voltar | Ficha fecha, foco volta ao card |

### Pontos de falha encontrados

| # | Achado | Quem achou | Resolução |
| --- | --- | --- | --- |
| 1 | Canal em duas categorias com fontes diferentes resolvia para o card errado | Revisor e QA | Resolução pela ocorrência que contém a fonte assistida |
| 2 | "ESPN CO" no histórico virava a ESPN do Brasil no recorte | Revisor e QA | Sem a edição no card, o item fica como está |
| 3 | Filme com nome de canal virava o canal | QA | Itens de filme e addon nunca resolvem por título |
| 4 | Índice do histórico montado na abertura e retendo o catálogo antigo | Revisor e QA | Uma passada por mudança, nada retido |
| 5 | Contagem de fontes alocava em cada card da tela | Revisor | Contagem sem alocação |
| 6 | Seletor de fonte do player com outra regra | Revisor e QA | Mesma lista na TV; o do celular ficou como estava |

### Melhorias possíveis

- "Favoritos" ainda mostra um card por fonte.
- Na abertura a frio a fileira pode mostrar os itens crus até a primeira
  resolução.
- O seletor de fontes do celular não usa a lista nova.

### Não verificado

- Tocar a segunda fonte pela ficha, a marca "Denunciada" e a lista de fontes
  dentro do player, na caixa.
- A placa neutra do card sem logo, na caixa.
- Os testes instrumentados novos (só compilam).
- O celular, inclusive a ficha deitada.

## 2026-12-14 — Moto G7: conferência de regressão da ATV-14 e da ATV-16

Build debug do `main` (`69565c0`) instalado no pacote de desenvolvimento; o
release do dono não foi tocado. Conferência de função, sem medição de
desempenho (debug não vale para isso).

| Verificação | Observado |
| --- | --- |
| Catálogo padrão no celular | "Todos os países", 45.550 canais; nenhum pedido de recorte |
| Cabeçalho | Com a contagem de canais e fontes, como antes |
| "Continue assistindo" | Um card por canal, com o nome do card |
| Ficha de um card com "4 fontes" | Lista as 4 fontes, com "Assistir agora" e favorito acima |

As capturas não foram versionadas: a tela mostra favoritos e histórico do
aparelho. Não verificado: ficha com o celular deitado, o seletor de fontes do
player e desempenho em release.

## 2026-12-14 — CAT-02 fase 2b, PR 1: sonda do índice de canais

O app conectado passa a perguntar ao servidor se ele oferece o índice de
canais e mostra a resposta no painel de conexões. Nenhuma lista mudou de
origem: o catálogo da tela continua sendo o do aparelho. Caixa de TV, build
release da branch `feat/cat-02-index-capability`, recorte "Brasil", três
rodadas de cada lado; o "antes" é o build do `main` que estava instalado.

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,83 | 1,86 | +0,03 |
| Carga do catálogo (s) | 0,73 | 0,74 | +0,01 |
| PSS na tela inicial (MB) | 49,4 | 48,5 | −0,9 |
| Heap Java (MB) | 14,7 | 14,5 | −0,1 |
| Heap nativo (MB) | 5,06 | 5,35 | +0,29 |
| PSS depois de navegar (MB) | 53,3 | 52,4 | −0,9 |
| Quadro p50 / p90 (ms) | 27 / 32 | 27 / 32 | 0 / 0 |

Relatório completo, gráfico e capturas em
[`2026-12-14-cat-02-b1`](../assets/android-bench/2026-12-14-cat-02-b1/report.md).

![Barras do antes e depois](../assets/android-bench/2026-12-14-cat-02-b1/chart.svg)

![Painel de conexões com o estado do índice](../assets/android-bench/2026-12-14-cat-02-b1/painel-indice.png)

### Roteiro na caixa

| Verificação | Observado |
| --- | --- |
| Sonda na abertura, pelo gateway, com o token do aparelho | Evento `channel_index_probed`, `trigger: sync`, `outcome: available`, 17 categorias, 6 s depois do catálogo |
| Painel de conexões | "Índice de canais do servidor disponível · 17 categorias." acima do botão novo |
| Foco | Três teclas para baixo a partir do fechar: VPN, testar conexão, "Verificar o índice de canais" |
| OK no botão | Evento com `trigger: retry`, `outcome: available`; a frase volta igual |

### Pontos de falha encontrados

- O relatório marca o heap nativo como regressão (+0,29 MB, +5,7% contra a
  margem de 5%). As faixas das rodadas se tocam (5,03–5,33 e 5,29–5,60) e o
  PSS total caiu; fica anotado, sem ação. É a terceira medição seguida com
  esse sinal no heap nativo.
- O foco do botão novo é o mesmo contorno fraco dos outros botões do painel
  ([ATV-11](../../.tasks/android/ATV-11-tv-settings.md)).
- No menu lateral o item em foco não se distingue na captura: cheguei a
  "Dispositivo e servidor" contando duas teclas para cima a partir do fim.

### Melhorias possíveis

- A sonda só sai depois de a sincronização do catálogo terminar; quando as
  listas dependerem do índice, ela pode sair junto com a abertura.

### Não verificado

- Os outros estados na caixa (servidor sem índice, token recusado, sem
  resposta): só nos testes da JVM.
- O celular.
- `IndexStatusFocusTest` (só compila).

## 2026-12-14 — CAT-02 fase 2b, PR 2: favoritos e "Continue assistindo" pelo índice

Com o índice do servidor disponível, as duas fileiras passam a usar os cards
que o servidor devolve para as chaves do histórico e dos favoritos; sem
resposta, a tela mostra o de antes. Caixa de TV, recorte "Brasil", três
rodadas de cada lado. O "antes" é o build release do `main` (`b90708f`, já
com o bump de toolchain); o "depois", o da branch `feat/cat-02-lookup-screens`.

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,80 | 1,87 | +0,07 |
| Carga do catálogo (s) | 0,73 | 0,74 | +0,01 |
| PSS na tela inicial (MB) | 48,7 | 48,8 | 0,0 |
| Heap Java (MB) | 14,5 | 14,7 | +0,2 |
| Heap nativo (MB) | 5,38 | 5,07 | −0,31 |
| PSS depois de navegar (MB) | 52,5 | 53,0 | +0,5 |
| Quadro p50 / p90 (ms) | 27 / 32 | 27 / 32 | 0 / 0 |

Nenhuma métrica piorou além da margem de ruído. Relatório completo em
[`2026-12-14-cat-02-b2`](../assets/android-bench/2026-12-14-cat-02-b2/report.md).

![Barras do antes e depois](../assets/android-bench/2026-12-14-cat-02-b2/chart.svg)

![Fileiras com os cards do índice](../assets/android-bench/2026-12-14-cat-02-b2/fileiras-indice.png)

![Ficha com o favorito marcado](../assets/android-bench/2026-12-14-cat-02-b2/ficha-favorito.png)

### Roteiro na caixa

| Verificação | Observado |
| --- | --- |
| Busca pelo gateway, com o token do aparelho | Evento `channel_index_lookup`: 35 chaves pedidas, 32 achadas, 1 lote, 149 ms e 156 ms em duas aberturas |
| "Continue assistindo" | Cards do servidor: os selos de fontes mudaram (um canal foi de "4 fontes" para "8 fontes") |
| Ficha de um card da fileira, coração vazio, OK no coração | Coração cheio e a fileira "Favoritos" aparece com um card |
| OK de novo no coração | Coração vazio, a fileira "Favoritos" some; dois eventos `favorite_toggled`, nenhum favorito a mais |

### Pontos de falha encontrados

- A busca ignora o recorte por país. Com "Brasil" em uso, o mesmo canal
  aparece com "25 fontes" em "Continue assistindo" (card do servidor, todas
  as edições) e com "4 fontes" na fileira da categoria (catálogo do
  aparelho). A ficha aberta de cada lugar lista fontes diferentes.
- O heap nativo, apontado como regressão nas três medições anteriores, caiu
  desta vez (−0,31 MB): reforça que era ruído.

### Melhorias possíveis

- A busca aceitar o país do recorte, para o card das duas fileiras bater com
  o da categoria.

### Não verificado

- O defeito que reprovou a primeira versão (favorito cuja fonte parou de
  funcionar): não dá para forçar só com teclas; fica nos testes da JVM.
- Dois favoritos do mesmo canal virando um card, e o foco durante a troca.
- Favorito achado só pelo nome, queda do índice e servidor sem a rota.
- O celular.

## 2026-12-14 — CAT-02, categoria paginada, filtros e fontes

Na MXQ, release sobre a base `8705bf6`, o controle abriu Esportes com
Brasil, Funcionando e Livre. A primeira página trouxe 40 de 101 canais.
Formato listou HLS (90), TS (38), DASH (7) e Outro (23). Um canal pode ter
mais de um formato. OK em HLS devolveu o foco ao filtro e a lista passou a
40 de 90. A rolagem ultrapassou a primeira página. A ficha de um canal
mostrou duas edições com bandeira, código, qualidade e saúde, sem abrir o
player. A validação da troca de fonte durante reprodução continua pendente.

![Opções de formato na categoria Esportes](../assets/android-bench/2026-12-14-cat-02-b3/formato.png)

![Ficha com edições BR e US e estados das fontes](../assets/android-bench/2026-12-14-cat-02-b3/ficha.png)

A captura de Formato ainda mostra 70 no botão Esportes, contagem do
catálogo local. O ajuste posterior usa o total do índice na aba ativa.
A gravação com painel aberto não sustentou 60 fps. Nos dois trechos com
pelo menos cinco quadros, `sim-fps` leu 19,1 e 24,4 fps. Não é uma medição
isolada de renderização. A bancada mede o app sem gravar nem espelhar.

### Comparação com compilação antecipada confirmada

A comparação inicial de 32 e 57 ms no p90 foi descartada. Após reinstalar
o APK final, a MXQ usava `interpret-only`. O mesmo APK passou de 57 ms em
uma rodada para 42, 44 e 42 ms depois de compilar em `speed`. O modo de
execução da primeira referência não foi registrado.

[Relatório das seis rodadas válidas](../assets/android-bench/2026-12-14-cat-02-b3/report.md).
O APK do PR (`3c45dbc7a407`) foi medido primeiro. O de referência
(`e1bc46fdc3e0`) foi compilado a partir de um arquivo Git do `main`
em `8705bf6`. A coluna de SHA do checkout identifica onde a bancada
rodou. O hash do APK identifica o binário instalado. Em ambos, a MXQ
confirmou `speed` e `kOatUpToDate` antes das três rodadas de cada build.

A abertura a frio ficou em 1,94 s nos dois. O PSS inicial foi de 48,1 MB
na referência e 48,0 MB no PR. O p90 foi de 44 e 42 ms respectivamente,
dentro da margem de 2 ms. Nenhuma métrica regrediu além da margem.
A fluidez absoluta segue abaixo de 60 fps. A bancada mede a tela inicial,
sem abrir a categoria. O pico de memória da categoria completa segue sem
medição. O app ainda mantém o catálogo móvel para a tela inicial e uso
offline. O botão Esportes e o total da grade passaram a coincidir.

![Esportes com a contagem do índice na aba ativa](../assets/android-bench/2026-12-14-cat-02-b3/esportes.png)

## 2026-12-14 — Cinema na TV: foco, paginação e volta (ATV-11)

Revisão da aba Cinema pelo controle remoto. Caixa de TV, build release
compilado em `speed`, recorte "Brasil", três rodadas. O "antes" é a medição
`cat02b3-speed` do build que virou o `main` (`e9f69ab`), feita horas antes em
outra sessão; o "depois", o da branch `fix/android-cinema-tv`. A bancada mede
a tela inicial, não o Cinema: aqui ela só prova que nada piorou.

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,94 | 1,86 | −0,07 |
| PSS na tela inicial (MB) | 48,0 | 48,0 | 0,0 |
| Heap Java (MB) | 14,8 | 14,7 | −0,1 |
| PSS depois de navegar (MB) | 51,6 | 52,4 | +0,8 |
| Quadro p50 / p90 (ms) | 32 / 42 | 27 / 34 | −5 / −8 |

Nenhuma métrica piorou além da margem de ruído. A queda no tempo de quadro
não é ganho desta mudança, que só toca o Cinema: a referência é de outra
sessão, e a mesma caixa já mediu 32 ms de p90 em 2026-12-14. Relatório em
[`2026-12-14-cinema-tv`](../assets/android-bench/2026-12-14-cinema-tv/report.md).

![Barras do antes e depois](../assets/android-bench/2026-12-14-cinema-tv/chart.svg)

![Ficha do episódio com o foco em Assistir](../assets/android-bench/2026-12-14-cinema-tv/ficha-episodio.png)

![Foco de volta ao episódio](../assets/android-bench/2026-12-14-cinema-tv/volta-episodio.png)

![Foco de volta ao pôster da série](../assets/android-bench/2026-12-14-cinema-tv/volta-grade.png)

![Busca com o teclado do app](../assets/android-bench/2026-12-14-cinema-tv/busca.png)

### Roteiro na caixa

| Verificação | Observado |
| --- | --- |
| Menu lateral, Cinema, aba Séries, abrir uma série | Lista de episódios com o foco no primeiro |
| OK num episódio | Ficha com o foco em "Assistir" |
| Voltar uma vez | Ficha fecha, foco no mesmo episódio |
| Voltar outra vez | Grade de pôsteres, "Séries" selecionada, foco no pôster da série (conferido no 1º e no 3º) |
| Lupa, teclas 1 e 2 | Campo com "12", foco na tecla, resultados filtrados |
| Voltar na busca | Busca fecha, foco na lupa, grade restaurada |

### Pontos de falha encontrados

- O cabeçalho da busca diz "3 títulos" e a grade mostra 2: o total é o do
  servidor, antes de tirar repetidos.
- O episódio de uma série com o nome entre aspas aparece com o nome da série
  repetido no título.
- No painel de conexões, "Cinema · filmes, séries e programas" abre o Hub no
  navegador (seletor "Abrir com" do Android), não a tela do app. O rótulo
  acima avisa, mas numa TV confunde.

### Cobertura medida (testes da JVM, `tools/coverage/coverage_android.sh`)

| Arquivo | Antes | Depois |
| --- | --- | --- |
| `CinemaState.kt` (novo) | não existia | 40/40 linhas, 76/77 ramos |
| `RemoteHubViewModel.kt` | 7/216 linhas | 28/227 linhas |
| `RemoteHubClient.kt` | 147/155 linhas | 149/155 linhas |
| App inteiro | 42,06% das linhas | 42,31% das linhas |

A tela (`RemoteHubScreen.kt`) é coberta por teste instrumentado, que o
coletor ainda não mede.

### Não verificado

- Reprodução de filme e de episódio com o build final (conferida antes das
  últimas correções).
- Ficha de título indisponível e título de addon, na caixa: só no teste
  instrumentado, no Moto G7.
- Abas Programas e Addons, e a rolagem até a segunda página, na caixa.

### Correção dos pontos de falha (mesmo dia)

Os três pontos acima foram corrigidos e conferidos na caixa, build release:
o painel de conexões abre o Cinema do app com o foco na aba "Filmes", a
busca por "12" em Séries mostra "2 títulos" sobre dois pôsteres, e o episódio
da série com aspas aparece só com o nome dele. Na mesma passada um episódio
tocou (15 s de posição, imagem na tela) e Voltar trouxe a ficha de volta com
o foco em "Assistir". Sem nova bancada: a mudança é de rótulos e de um botão.
Continuam sem conferência na caixa as abas Programas e Addons, a segunda
página da grade e a ficha de título indisponível.

### Conferência da 1.25.0 publicada (2026-12-15)

Fecha o que tinha ficado sem verificação. Na caixa de TV foi instalado o APK
da release (`StreamWorks-Android-1.25.0.apk`, `versionCode` 55), com o
checksum conferido contra o `SHA256SUMS` assinado.

| Verificação | Onde | Observado |
| --- | --- | --- |
| Suíte instrumentada completa | Moto G7, pacote de desenvolvimento 1.25.0 | 33 testes aprovados |
| Botão "Cinema" do painel de conexões | Moto G7, pelo toque | Abre o Cinema do app; "Estado do servidor" é o único atalho sob "Hub no navegador"; Voltar retorna à tela inicial |
| Aba Programas | Caixa, pelo controle | "Nenhum título disponível aqui." com o foco em "Tentar novamente"; o servidor tem zero programas neste catálogo |
| Aba Addons | Caixa, pelo controle | 447 títulos; a ficha abre com o foco em "Assistir" e Voltar devolve o foco ao mesmo pôster |
| Tocar um título de addon | Caixa | Streams resolvidos em menos de 1 s, reprodução com 17 s de posição e imagem na tela; Voltar traz a ficha com o foco em "Assistir" |

Continua sem conferência em aparelho: a tela "Buscando streams…" (a busca foi
rápida demais para capturar), a ficha de título indisponível, a segunda
página da grade e a aba Programas com conteúdo. As capturas do celular não
foram versionadas.

### Segunda passada na 1.25.0 publicada (2026-12-15)

Mesma caixa, mesmo APK da release. Fecha o que dava para fechar do que
tinha ficado e faz um teste de fumaça das novidades do app nesta versão.

| Verificação | Observado |
| --- | --- |
| Segunda página da grade do Cinema | 46 linhas para baixo em Filmes (cerca de 276 pôsteres): a ordem continua, o foco acompanha, heap Java de 35 MB e PSS de 80 MB nessa profundidade |
| "Buscando streams…" num título de addon | Flagrado por gravação da tela: o botão troca o texto e mantém o contorno de foco; depois toca (10 s de posição) |
| Categoria com o índice do servidor | Esportes: "40 de 101 canais", sete filtros, com País Brasil, Saúde Funcionando e Classificação Livre por padrão; a segunda página chegou em 224 ms |
| Tocar um canal da categoria | Ficha, "Assistir agora", reprodução em 1,5 s até o primeiro quadro |
| Trocar de canal no player | A tecla de canal trocou para outro canal de esportes, também em reprodução |

![Botão em "Buscando streams…" com o foco](../assets/android-bench/2026-12-14-cinema-tv/buscando-streams.png)

![Grade de filmes 46 linhas abaixo](../assets/android-bench/2026-12-14-cinema-tv/grade-pagina.png)

![Categoria Esportes com os filtros](../assets/android-bench/2026-12-14-cinema-tv/categoria-filtros.png)

#### Pontos de falha encontrados

- O mesmo filme aparece em quatro cards na grade, com variações do título
  ("3 Histórias de Amor", com "(2021)", com "[L]"): a junção de repetidos só
  pega títulos idênticos.
- Alguns pôsteres ficam como caixa vazia, sem a inicial do título que os
  outros sem capa mostram.

#### O que não dá para conferir na caixa hoje

- Ficha de título indisponível: numa amostra de 800 filmes do servidor todos
  têm URL tocável. O caso roda em aparelho físico no teste instrumentado
  (`cinemaDetailWithoutPlayableUrlFocusesBack`, Moto G7).
- Aba Programas com conteúdo: o catálogo publicado tem zero programas.
- A sincronização logo depois de uma publicação (ronda do servidor): depende
  do daily com run novo.

### Correção dos dois achados da segunda passada (2026-12-15)

Caixa de TV, build release da branch `fix/android-cinema-posters`.

| Verificação | Antes | Depois |
| --- | --- | --- |
| "3 Histórias de Amor" na grade de filmes | Quatro cards (com e sem o ano, com e sem "[L]") | Dois: o filme e a versão "[L]" |
| Pôster cuja capa não carrega | Caixa vazia | A inicial do título, como no título sem capa |
| Subir oito linhas de uma vez na grade | O pôster em foco ficava acima da área visível, sem contorno na tela | O contorno fica num pôster visível |

![Grade com os repetidos juntados e as iniciais](../assets/android-bench/2026-12-14-cinema-tv/grade-repetidos-depois.png)

| Foco fora da tela | Foco visível |
| --- | --- |
| ![Contorno numa linha que não é a do foco](../assets/android-bench/2026-12-14-cinema-tv/foco-fora-antes.png) | ![Contorno no pôster em foco](../assets/android-bench/2026-12-14-cinema-tv/foco-fora-depois.png) |

O terceiro defeito apareceu ao conferir os outros dois: segurando a seta, a
rolagem do Compose perdia o passo do foco. A grade agora rola até o pôster em
foco depois de o foco assentar.

Durante a conferência o Cinema mostrou "Servidor respondeu HTTP 502" uma vez:
uma implantação reiniciava o control-room naquele minuto. "Tentar novamente"
resolve; a mensagem não diz que é passageiro.

Não verificado: a mesma coisa no celular, e a grade de Séries.


## 2026-12-15 — Primeira sincronização depois de uma publicação (ronda do v2)

Confere em produção a ronda `warm_catalog_v2` do PR #178, que remonta o
catálogo v2 do run novo antes do primeiro pedido (entrada "Primeiro manifesto
por país depois de uma publicação estourava o tempo do app" em
[`BUGS.md`](../../.tasks/testing/BUGS.md)). Caixa de TV com o build release da
branch `fix/android-cinema-posters` (o da seção anterior), escopo Brasil.
Servidor no `main` em `81fa4d1`.

| Hora (-03) | Evento |
| --- | --- |
| 01:54 | Última abertura do app na caixa, ainda no run `fd50a00d` |
| 03:27 | Implantação automática do `main` recria o control-room |
| 04:44 | O daily termina (44 min) e publica o run `909aa9a5` |
| 11:15 | Primeira abertura do app na caixa depois da publicação |

Abertura a frio (`am force-stop` e `am start -W`), tempos tirados de
`files/diagnostics/events.jsonl`, de `cache_loaded` a
`published_snapshot_loaded`:

| Abertura | Run no cache → run no servidor | Canais | Sincronização | Resultado |
| --- | --- | --- | --- | --- |
| 1ª depois da publicação | `fd50a00d` → `909aa9a5` | 2454 → 3063 | 10,4 s | Sincronizou na primeira tentativa, sem `SocketTimeoutException`; 13 pedaços do run antigo podados |
| 2ª, mesmo run | `909aa9a5` → `909aa9a5` | 3063 | 0,31 s | Só o manifesto |

O estouro de 2026-12-14 não se repetiu. A medição não prova a ronda: o
control-room reiniciou às 03:27, depois do último uso da caixa, e a lista de
países pedidos vive só no processo. Sem pedido v2 entre a reinicialização e a
publicação, a ronda não tinha país para remontar, e o recorte do Brasil foi
montado no primeiro pedido depois das 04:44, da caixa ou de outro aparelho.
Os logs do control-room e do gateway não registram pedidos nem a ronda.

### Segunda rodada, com o log das montagens (2026-12-15, tarde)

O PR #197 pôs uma linha no log do control-room por montagem do v2 (run,
escopo, tempo e "pela ronda" ou "pelo pedido"). A implantação automática dele
recriou o control-room às 13:42.

| Momento (-03) | Origem | O que montou | Tempo |
| --- | --- | --- | --- |
| 04:45, publicação do run `909aa9a5` | Aquecimento do `publish_to_host.sh` | Geração completa, com a carga da playlist nova | 91,6 s (curl) |
| 13:42, depois da implantação | Aquecimento do `deploy_host.sh` | Geração completa, com a carga da playlist | 8,1 s (curl), 656 ms só a geração |
| 13:42, abertura da caixa | Pedido da caixa | Recorte BR | 527 ms |
| 13:44, abertura do celular | Pedido do celular | Nada: a geração completa já estava pronta | — |

Na abertura das 11:15 a geração completa já existia (aquecida às 04:45), e só
faltava o recorte BR, que leva cerca de 0,5 s no host. Quase todos os 10,4 s
da caixa foram, então, download e gravação dos pedaços do run novo no
aparelho. A divisão é inferida: o recorte das 11:15 não ficou no log, que
ainda não existia.

Celular (Moto G7, build debug 1.25.0, catálogo sem escopo de país), primeira
abertura depois da publicação:

| Run no cache → run no servidor | Canais | Sincronização | Resultado |
| --- | --- | --- | --- |
| `fd50a00d` → `909aa9a5` | 47.447 → 8.261 | 14,4 s | Sincronizou, sem erro; 94 pedaços antigos podados (43 MB) |

O servidor não montou nada para o celular, então os 14,4 s são todos do
aparelho. A queda de canais vem do daily de 2026-12-15, que perdeu uma fonte
esvaziada (entrada "Fonte esvaziada derrubou 85% do catálogo publicado pelo
daily" em [`BUGS.md`](../../.tasks/testing/BUGS.md), corrigida no #197).

### Ronda depois de uma publicação (2026-12-16)

Conferida no daily manual `a5bddcb1`, disparado às 10:42 de 2026-12-16 para
ter uma publicação nova sem reinício do control-room no meio. A caixa pediu o
recorte BR às 10:42, ainda no run `46d08b0f` (`v2 montado pelo pedido: run
46d08b0f, escopo BR, 1174 ms`); o snapshot `a5bddcb1` foi publicado às 11:42 e
nenhum aparelho pediu nada depois disso. Log do control-room (o mesmo processo
desde 01:32):

| Momento (-03) | Linha do log | O que montou |
| --- | --- | --- |
| 11:45:39 | `v2 montado pelo pedido: run a5bddcb1, escopo completo, 4146 ms` | Geração completa, pedida pelo aquecimento do `publish_to_host.sh` |
| 11:45:41 | `v2 montado pela ronda: run a5bddcb1, escopo BR, 1656 ms` | Recorte BR, montado pela ronda 2 s depois, sem pedido de aparelho |

A ronda faz o que prometia: o primeiro aparelho a pedir BR depois da
publicação acha o recorte pronto. A geração completa nunca aparece "pela
ronda" depois de uma publicação, porque o aquecimento a pede antes (a ronda
roda a cada 30 s). A prova vale só enquanto o processo não reinicia: um
reinício entre o pedido e a publicação apaga a lista de países
([AUD-54](../../.tasks/audit/AUD-54-v2-round-forgets-scopes.md)), como nas
tentativas de 2026-12-15 e da madrugada de 2026-12-16.

### Ronda nos dailies agendados (2026-12-21 e 2026-12-22)

Conferida no log do control-room do host de publicação e no journal do job
`publish` da máquina de cálculo. O control-room roda o `main` em `deceff4`,
que contém o PR #178. É o mesmo processo desde 00:28 de 2026-12-21, sem
reinício até a medição. Um aparelho pediu o recorte BR à 01:11 de 2026-12-21
(`v2 montado pelo pedido: run a43e616e, escopo BR, 952 ms`), e a lista de
países da ronda nasceu desse pedido.

| Daily | Run antigo → novo | Snapshot publicado (-03) | Aquecimento do `publish_to_host.sh` | Ronda |
| --- | --- | --- | --- | --- |
| 2026-12-21 | `a43e616e` → `a9794d86` | 05:21:28 | 182,9 s (curl), geração em 5459 ms | `escopo BR, 1250 ms`, 1 s depois |
| 2026-12-22 | `a9794d86` → `d41c313f` | 05:41:35 | 95,2 s (curl), geração em 4482 ms | `escopo BR, 1810 ms`, 2 s depois |

Nas duas publicações, a geração completa aparece "pelo pedido", e o pedido é
o aquecimento do próprio publicador: o journal dele mostra `catálogo v2
aquecido: HTTP 200` no mesmo segundo da linha do log. Nenhuma linha "pelo
pedido" de aparelho aparece depois da publicação. A ronda funcionou em dois
dailies agendados seguidos, sem daily manual, porque nenhum reinício apagou a
lista de países entre eles
([AUD-54](../../.tasks/audit/AUD-54-v2-round-forgets-scopes.md)).

A sincronização no aparelho não foi medida: em 2026-12-22 a caixa de TV não
respondia por USB nem pela rede (ping e porta ADB sem resposta), e o Moto G7
ficou fora por regra.

### Não verificado

- Por que o aquecimento depois de uma troca de run leva mais de dez vezes o de
  um processo recém-iniciado (8,1 s): 91,6 s em 2026-12-15, 97,5 s (montagem
  em 5,2 s) e 175,5 s (montagem em 4,1 s) em 2026-12-16,
  182,9 s (montagem em 5,5 s) em 2026-12-21 e 95,2 s (montagem em 4,5 s) em
  2026-12-22
  ([AUD-53](../../.tasks/audit/AUD-53-v2-warmup-slow.md)).

## 2026-12-15 — App relata se cada reprodução abriu (AUD-19)

O player do app passa a relatar ao servidor, uma vez por tentativa, se a
reprodução chegou ao primeiro quadro (`started`, com o tempo) ou se desistiu
antes (`failed`, com a classe do erro do Media3). É o último degrau do funil
do run ([AUD-19](../../.tasks/audit/AUD-19-funnel-not-measured.md)); o
servidor e a PWA entraram no #201 e no #202. Caixa de TV, build release
compilado em `speed`, três rodadas. Antes: `main` em `59dfd38`. Depois: o
ramo `feat/aud-19-android-playback`.

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,79 | 1,80 | +0,01 |
| Carga do catálogo (s) | 0,69 | 0,67 | −0,02 |
| PSS na tela inicial (MB) | 50,4 | 51,4 | +1,0 (+2,0%) |
| Heap Java (MB) | 15,2 | 15,2 | 0,0 |
| PSS depois de navegar (MB) | 53,8 | 54,5 | +0,7 (+1,3%) |
| Quadro p50 / p90 / p95 (ms) | 27 / 34 / 38 | 27 / 34 / 38 | 0 |

Nenhuma métrica piorou além da margem de ruído. Relatório em
[`2026-12-15-aud-19`](../assets/android-bench/2026-12-15-aud-19/report.md).

![Barras do antes e depois](../assets/android-bench/2026-12-15-aud-19/chart.svg)

### Roteiro na caixa

| Verificação | Observado |
| --- | --- |
| Abrir o app, OK em "Assistir" no destaque | Canal toca; `ready` em 5.107 ms |
| 10 s depois | Diagnóstico `events_sent count=1 status=200`; fila do app vazia |
| Host de publicação | `data/playback-stats/live-c208589e….json` com `android-tv: started 1`, faixa de 5 s |
| Ciclo seguinte do job de publicação | `funnel-c208589e….json` no laptop com a seção `playback` (1 tentativa, 100%, p50 5 s) |
| Mesmo roteiro com o APK final | `ready` em 5.844 ms, envio `200`, host com `started 2` |

### Pontos de falha encontrados

- A rota nova do gateway não entrou no ar com a implantação do #201: o
  deploy recriava só o control-room, e o Caddy lê o `Caddyfile` por bind
  mount, sem API de administração. Corrigido no #203, que recriou o gateway
  sozinho na implantação seguinte.
- A primeira bancada do depois travou a caixa no meio das teclas da rodada 1
  (ADB pelo USB em timeout, rede sem ping), e o dono a reiniciou na mão. O
  log da caixa (`mxq-log`) para às 23:30:27 sem erro do app, sem pânico do
  kernel e sem watchdog; a placa de captura HDMI caiu no mesmo hub USB no
  mesmo período (`error -71`). A bancada repetida rodou inteira, com a caixa
  respondendo ao ping a cada 10 s e sem reinício (uptime contínuo). A causa
  provável é a caixa ou o hub, não o app; não foi confirmada.
- Revisão do diff: a fila em arquivo era gravada na thread principal (o
  listener do player chama dali). Passou para uma corrotina de I/O, uma
  gravação por vez. O teste do envio disputava a resposta do servidor de
  teste com o envio da abertura do app e falhou uma vez no gate; ficou
  determinístico (espera a última gravação, envio agendado desligado no
  teste) e passou 3 vezes seguidas.

### Não verificado

- A bancada mediu o APK `d2607f3c`, de antes das duas correções da revisão
  (gravação fora da thread principal e o ajuste do teste). O APK final
  (`87b7318b`) só passou pelo roteiro funcional acima.
- O caminho `failed` e o tipo `vod` só têm teste JVM; na caixa só abriu um
  canal ao vivo que tocou.
- O Moto G7 não foi tocado nesta tarefa.

## 2026-12-26: "Ao vivo" com guia e vídeo na caixa (ATV-17, ATV-08, UX-03)

Caixa de referência (Android 7.1.2, 1 GB, Mali-400) com o teto da CPU em
1008 MHz. Cópias release com R8 e AOT, assinadas com chave de teste, ligadas a
um backend isolado com 7.333 canais. Roteiro: 144 teclas em 12 voltas (duas
fileiras para baixo, quatro cartões para a direita e a volta), duas rodadas.

| Medida | 1.27.1 (início) | "Ao vivo" antes | "Ao vivo" depois |
| --- | --- | --- | --- |
| Abertura a frio (ms) | 1.967–1.981 | 1.414–1.421 | 1.419–1.528 |
| Quadros lentos | 36–40% | 55–70% | 36% |
| p50 / p90 (ms) | 31 / 38 | 34–38 / 46–53 | 30–31 / 42–44 |
| p95 / p99 (ms) | 40–42 / 48 | 48–57 / 61–81 | 48–53 / 69–73 |
| PSS no fim (MB) | 75–78 | 78 | 82–83 |

A 1.27.1 foi medida na tela inicial, que não tinha guia nos cartões; a
comparação justa do mesmo conteúdo é entre as duas últimas colunas.

O que mudou, na ordem do efeito:

- O cartão focado não é mais desenhado por dentro de um recorte arredondado:
  de 53–54% para 36% de quadros lentos.
- As fileiras e os cartões vizinhos ficam prontos antes da tecla
  (`cacheWindow`). Montar uma fileira na hora custava ~86 ms e dava quadros de
  mais de 100 ms. Custa ~4 MB de PSS.
- A barra do programa são dois retângulos, sem o indicador do Material, e o
  fundo do cartão deixou de ser pintado duas vezes.
- A rolagem do foco deixa o título da fileira na tela.

### Vídeo

Stream sintético de 30 quadros/s na rede local, duas aberturas por formato, de
12 e 30 s, com `OMX.rk.video_decoder.avc`:

| Formato | Primeiro quadro (ms) | Quadros perdidos |
| --- | --- | --- |
| HLS 720p | 1.131 / 1.098 | 0 |
| HLS 1080p | 1.200 / 1.241 | 0 |
| MPEG-TS 720p | 1.005 / 979 | 0 |
| MPEG-TS 1080p | 1.113 / 1.102 | 0 |

`tools/android_bench.sh --play` usa o APK de teste, sem R8 nem AOT, e marca
mais: 2.227 ms no MPEG-TS 720p.

### Cor de fundo do cartão

2,5 ms por logo novo (p90 de 3,7–4,3 ms) e 0,1 ms em cache, fora da thread
principal, em 60 logos de 256 px (`LogoPaletteCostTest`, APK de teste).

## 2026-12-27 — teto do cache de imagens com `largeHeap`

O cache de capas e logos do nível `LOW` pedia 15% do heap ao Coil. Com
`largeHeap` no manifesto, o Coil conta sobre o heap grande: 77 MB nos 512 MB da
caixa, e não os 29 MB dos 192 MB normais. No Android 7 os bitmaps ficam no heap
Java. O teto agora sai do heap normal.

Emulador de TV (API 24, 1 GB), com os limites de heap da caixa (192 e 512 MB),
APK de teste, servidor sintético com capas JPEG de 500×750. Uma rodada por APK,
156 teclas para baixo no Cinema:

| Ponto | Heap Java antes | Heap Java depois | PSS antes | PSS depois |
| --- | --- | --- | --- | --- |
| Cinema aberto | 10,7 MB | 11,2 MB | 68 MB | 68 MB |
| 113 capas | 25,4 MB | 25,6 MB | 86 MB | 87 MB |
| 251 capas | 39,8 MB | 40,6 MB | 103 MB | 102 MB |
| 390 capas | 54,3 MB | 41,7 MB | 118 MB | 106 MB |
| 533 capas | 69,0 MB | 42,1 MB | 133 MB | 105 MB |

O contador de capas é da rodada "antes"; na "depois" as mesmas teclas leram as
capas do disco.

Na caixa, com o app de teste (`com.streamworks.android.debug`, build release com
R8, AOT `speed`) ao lado do app do dono, catálogo e capas reais (28.870 filmes)
de uma cópia isolada do servidor. Uma passada encheu o cache em disco e foi
descartada; depois, antes/depois/antes/depois, com 52 teclas para baixo entre as
leituras:

| Ponto | Heap Java antes | Heap Java depois | PSS antes | PSS depois |
| --- | --- | --- | --- | --- |
| Início | 35,8 / 35,8 MB | 35,8 / 35,7 MB | 78 / 79 MB | 77 / 78 MB |
| Cinema aberto | 38,4 / 38,5 MB | 38,5 / 38,5 MB | 87 / 89 MB | 91 / 92 MB |
| 52 linhas | 63,9 / 64,2 MB | 65,1 / 65,1 MB | 119 / 122 MB | 119 / 119 MB |
| 104 linhas | 89,2 / 91,2 MB | 70,4 / 70,8 MB | 145 / 144 MB | 138 / 125 MB |
| 156 linhas | 114,0 / 119,3 MB | 72,2 / 72,1 MB | 174 / 181 MB | 141 / 130 MB |

Antes, o heap Java crescia uns 25 MB a cada 52 linhas até o fim da medição; com
a correção ele para perto de 72 MB.

Mesma caixa e mesmo APK, `tools/android_bench.sh tv`, três rodadas: abertura a
frio de 1.303, 1.426 e 1.288 ms, PSS parado de 80 a 81 MB e 22 MB de arquivos no
aparelho. Pelo diagnóstico do app, o recorte da home fica pronto de 0,80 a
0,86 s depois de o processo iniciar, em cinco aberturas; o catálogo completo entra
4,7 s depois, com a tela já em uso. O app de teste não tem favoritos nem
recentes, e a home vazia rende poucos quadros: a fluidez desta rodada não vale
como comparação.

## 2026-12-28 — ATV-22: montar o catálogo sem servidor

Caixa (Android 7.1.2, 1 GB), app de teste em release com R8, dados limpos a cada
rodada, as 85 listas do aplicativo: 38.798 entradas viram 28.581 canais. O tempo
vai da abertura da activity até o fim do agrupamento, pelo log do app.

| Versão | Até o fim do agrupamento | Só o agrupamento |
| --- | --- | --- |
| 1.27.1 | mais de 30 min (interrompido) | — |
| Condição de texto antes de cada regex | 515 s | — |
| `Matcher` reaproveitado e resumo por lista | 133 s | — |
| Regex só quando a condição passa | 82 s | 37 s (36,6 / 36,9 / 36,6) |

O fim do agrupamento não é o fim da espera. A tela inicial só abria depois de o
catálogo ir para o disco, e o serializador gravava 512 bytes por vez. Com o
código compilado (AOT), até a tela inicial ("Fully drawn"):

| Versão | Até a tela inicial | Gravar 29 MB |
| --- | --- | --- |
| Antes do tampão | 141,7 s (uma rodada, com ~13 s de amostragem de pilhas) | ~70 s |
| Tampão de 64 KB e tela antes do cache | **71 s** (74,5 / 71,5 / 71,3) | ~7 s, com a tela já em uso |

O tempo não estava na regex, e sim no registro de memória nativa que o Android 7
faz por `Matcher`: a cada poucos milhares ele força uma coleta de lixo de ~640 ms.
Foram 379 coletas em poucos minutos antes, e de 59 a 63 na montagem inteira depois.
PSS ao fim: 126–127 MB.

As versões intermediárias foram medidas com a caixa e o notebook sob carga; valem
como ordem de grandeza. A saída das 85 listas é idêntica byte a byte à da versão
anterior, na JVM.

## UX-10 — perfil compartilhado e orçamento no emulador (2026-12-28)

A variante de coleta (`nonMinifiedRelease`) e a de medição
(`benchmarkRelease`, com R8) incluem a `BenchmarkActivity`. Ela monta a
`StreamworksRoot` com 24 categorias de 12 canais e o vídeo local do teste de
addons. A entrada offline do `CatalogViewModel` evita a sincronização. O
release normal não recebe essa atividade, o catálogo nem a mídia de teste.

No celular, a coleta abre a tela inicial, rola, escolhe um cartão, abre a
ficha e aciona o player. A TV usa a mesma AVD com o modo de TV do Compose e
teclas do D-pad até o player. Para atualizar o perfil, use uma AVD descartável
API 33 ou superior como único aparelho conectado. Os APKs de coleta usam o
mesmo identificador do app. Na pasta `apps/android`, execute
`./gradlew :app:generateReleaseBaselineProfile --no-daemon -PstreamworksCatalogUrl=`
e confira o diff em `app/src/release/generated/baselineProfiles/`. A geração
automática fica desligada para compilar o release sem aparelho. O R8 reescreve
as regras para o DEX final e o ProfileInstaller atende a partir da API 24.

O workflow Desempenho Android roda às 06h27 UTC ou por disparo manual.
Exige o perfil instalado e mede cinco rodadas por cenário em API 34. O
artefato da execução mantém JSON, traces e logs por 30 dias.
A abertura inclui a montagem do catálogo sintético. As metas de tempo até a
tela utilizável, fluidez e memória do [design](android-design.md) continuam
dependendo da medição do release no aparelho físico.

### Histórico e regressão

`tools/ci/android_benchmark_history.py` junta cada execução ao histórico da
anterior, mostra a tabela no resumo do job e reprova quando uma medida passa do
limite. O histórico guarda todas as medições; a referência só usa as aceitas. O
limite é a menor destas contas:

- mediana das últimas dez aceitas mais a tolerância: pega a piora de uma vez;
- mediana das cinco primeiras aceitas mais a tolerância: pega a piora lenta, que
  arrastaria a mediana recente junto;
- teto absoluto, o único que vale com menos de cinco aceitas.

| Medida | Tolerância | Teto absoluto |
| --- | --- | --- |
| Mediana da abertura até o primeiro quadro | 65% | 6.000 ms |
| p90 de CPU por quadro na rolagem | 90% | 250 ms |

Uma regressão reprova todas as noites até o app melhorar. Quando o patamar muda
por motivo legítimo (imagem do runner, versão do emulador), recomece a
referência no disparo manual, com o motivo:

```bash
gh workflow run android-benchmark.yml --ref main -f reset_reference='emulador 38'
```

O recomeço não apaga medição. A tabela marca a execução em que ele aconteceu, e
o motivo continua embaixo dela depois que a linha sai das últimas catorze. As
cinco execuções seguintes voltam a valer só pelo teto.

O histórico é o artefato `android-benchmark-history`, guardado por 90 dias e
renovado a cada execução. O script o procura nas execuções concluídas deste
workflow, inclusive as reprovadas. O `main` só continua o próprio histórico. O
disparo num ramo continua o do ramo ou, na primeira vez, parte do `main`; assim
dá para comparar uma mudança antes do merge.

Cada registro é conferido antes da conta. Se o artefato mais novo não serve, vale
o anterior, com aviso no log. Se há histórico publicado e nenhum serve, o job
falha com exit 2 e não publica nada, até alguém recomeçar a referência.

O GitHub guarda uma só execução pendente por ramo: com uma medição em curso e
outra na fila, um terceiro disparo cancela a da fila, junto com o
`reset_reference` dela. A opção `queue: max` evitaria isso, mas o actionlint
1.7.12 do gate recusa a chave. Confira na lista de execuções se o recomeço rodou.

A tolerância é o dobro do maior desvio sobre a mediana em oito execuções do
mesmo app, em 2026-12-28 e 2026-12-29:

| Execução | Processador do runner | Abertura | Rolagem p90 |
| --- | --- | --- | --- |
| 52342514121 | não registrado | 1.088,8 ms | 8,8 ms |
| 52550139684 | não registrado | 1.008,3 ms | 8,7 ms |
| 52616172803 | AMD EPYC 9V74 | 1.409,9 ms | 10,7 ms |
| 52617405222 | Intel Xeon 6975P-C | 956,2 ms | 8,6 ms |
| 52618039977 | Intel Xeon 8573C | 1.321,2 ms | 12,7 ms |
| 52618709898 | AMD EPYC 9V74 | 1.116,3 ms | 8,8 ms |
| 52619404527 | AMD EPYC 9V74 | 987,0 ms | 8,1 ms |
| 52619923864 | AMD EPYC 9V45 | 1.024,6 ms | 7,8 ms |
| Mediana | | 1.056,7 ms | 8,8 ms |
| Pior desvio | | +33% | +45% |

Separar o histórico por processador não ajuda: o mesmo modelo mediu de 987 a
1.410 ms. Regressão menor que a tolerância aparece na tabela, mas só a bancada em
aparelho físico a confirma.

### Validação local em 2026-12-28

A AVD API 37 completou as duas jornadas de coleta (190,4 s). A união das
regras por classe e método, sem a atividade de teste, produziu 26.828 regras.
O APK release sem assinatura contém 15.919 bytes de perfil e 2.140 bytes
de metadados. O launcher de TV e o banner continuam no manifesto.

Em `benchmarkRelease` com `CompilationMode.Partial(BaselineProfileMode.Require)`,
a mediana até o primeiro quadro foi de 1.616,1 ms e o p90 de CPU por quadro
foi de 130,2 ms. O verificador do workflow aceitou o JSON das duas medições.

### Medição em aparelho físico (2026-12-28)

App de teste em release com R8. "Só o perfil" é `speed-profile`, o estado a que o
Android chega sozinho depois de instalar; "compilação total" é `speed`.

Caixa (Android 7.1.2, 1 GB), cinco aberturas a frio e 72 teclas de rolagem na tela
Ao vivo:

| Versão | Abertura (mediana) | Quadros lentos | p50 / p90 |
| --- | --- | --- | --- |
| Sem perfil, recém-instalado | 1.825 ms | 82% | 53 / 101 ms |
| Sem perfil, compilação total | 1.610 ms | 60% | 36 / 61 ms |
| **Só o perfil** | **996 ms** | 56% | 34 / 61 ms |

A abertura fica abaixo da meta de 1,5 s. A fluidez não chega aos 10% de quadros
lentos: o limite da caixa é a GPU, como na medição da ATV-09.

Moto G7 (API 35), `tools/android_bench.sh phone`, medianas:

| Versão | Abertura | Tela completa | Quadros lentos | p50 / p90 | PSS parado |
| --- | --- | --- | --- | --- | --- |
| 1.27.1 publicada, compilação total | 561 ms | 819 ms | 12,6% | 40 / 48 ms | 136 MB |
| Candidata sem perfil, compilação total | 484 ms | 617 ms | 10,8% | 32 / 44 ms | 131 MB |
| **Candidata, só o perfil** | **362 ms** | **493 ms** | 9,7% | 36 / 44 ms | 113 MB |

A 1.27.1 é o app do dono, com outro catálogo e outros recentes: a comparação com
ela é indicação. As duas candidatas usam os mesmos dados.
