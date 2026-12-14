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
