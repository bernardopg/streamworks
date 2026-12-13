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
