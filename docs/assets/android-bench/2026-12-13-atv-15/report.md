# ATV-15: cache do catálogo no aparelho

| | Antes | Depois |
| --- | --- | --- |
| Rótulo | atv13-b | atv15-depois |
| Alvo | tv | tv |
| Pacote | com.streamworks.android | com.streamworks.android |
| Versão | 1.24.0 (54) | 1.24.0 (54) |
| APK (sha256) | n/d | 37d22e2538c0 |
| SHA do checkout | 7781042 (árvore suja) | 1d472f6 (árvore suja) |
| Aparelho | TVBOX, API 25 | TVBOX, API 25 |
| Aparelho físico | sim | sim |
| Build depurável | não | não |
| Medido em (UTC) | 2026-12-14T01:03:41Z | 2026-12-14T02:28:26Z |
| Rodadas | 3 | 3 |

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,82 (1,81–1,85) | 1,88 (1,86–1,88) | +0,05 (+3,0%) |
| Displayed (s) | n/d | n/d | n/d |
| Fully drawn (s) | n/d | n/d | n/d |
| Carga do catálogo (s) | 10,6 | 11,0 | +0,5 (+4,4%) |
| PSS na tela inicial (MB) | 139 (139–140) | 140 (139–141) | +1 (+0,8%) |
| Heap Java (MB) | 102 (102–103) | 102 (102–102) | 0 (0%) |
| Heap nativo (MB) | 6,81 (6,43–7,23) | 7,70 (6,75–7,74) | +0,89 (+13%) |
| PSS depois de navegar (MB) | 146 (146–146) | 146 (146–146) | 0 (−0,1%) |
| Dados do app (MB) | 150,9 | 79,6 | −71,4 (−47%) |
| Quadros lentos (%) | 99,0 (99,0–99,3) | 99,3 (98,7–99,7) | +0,3 (+0,3%) |
| Quadro p50 (ms) | 27 | 27 | 0 (0%) |
| Quadro p90 (ms) | 32 | 34 (32–34) | +2 (+6,2%) |
| Quadro p95 (ms) | 36 (36–38) | 36 (36–38) | 0 (0%) |
| Quadro p99 (ms) | 57 | 57 | 0 (0%) |
| Quadros medidos | 301 (300–302) | 301 (300–301) | 0 (0%) |

Valores: mediana das rodadas, com mínimo e máximo entre parênteses. Margem de ruído: ±5% em memória, ±2 ms em tempo de quadro e ±5% no resto.

## Regressões

- Regressão: Heap nativo (MB): 6,81 (6,43–7,23) antes, 7,70 (6,75–7,74) depois, +0,89 (+13%); margem de ±5%.

![Barras: ATV-15: cache do catálogo no aparelho](chart.svg)

## Capturas

| Tela | Antes | Depois |
| --- | --- | --- |
| Tela inicial | ![Tela inicial, antes](antes/home.png) | ![Tela inicial, depois](depois/home.png) |
| Fileiras | ![Fileiras, antes](antes/rows.png) | ![Fileiras, depois](depois/rows.png) |
| Ficha | ![Ficha, antes](antes/detail.png) | ![Ficha, depois](depois/detail.png) |
