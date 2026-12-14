# ATV-16: defeitos da tela inicial da TV

| | Antes | Depois |
| --- | --- | --- |
| Rótulo | atv14-brasil | atv16-depois |
| Alvo | tv | tv |
| Pacote | com.streamworks.android | com.streamworks.android |
| Versão | 1.24.0 (54) | 1.24.0 (54) |
| APK (sha256) | 4141c9e9a7f2 | 3c5f87aa803d |
| SHA do checkout | b422caf (árvore suja) | b422caf (árvore suja) |
| Aparelho | TVBOX, API 25 | TVBOX, API 25 |
| Aparelho físico | sim | sim |
| Build depurável | não | não |
| Medido em (UTC) | 2026-12-14T09:04:25Z | 2026-12-14T09:37:36Z |
| Rodadas | 3 | 3 |

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,82 (1,81–1,83) | 1,81 (1,80–1,95) | −0,01 (−0,6%) |
| Displayed (s) | n/d | n/d | n/d |
| Fully drawn (s) | n/d | n/d | n/d |
| Carga do catálogo (s) | 0,74 | 0,72 | −0,01 (−1,6%) |
| PSS na tela inicial (MB) | 47,3 (47,1–47,4) | 48,7 (48,3–51,5) | +1,3 (+2,8%) |
| Heap Java (MB) | 14,3 (14,2–14,4) | 14,4 (14,3–16,2) | +0,1 (+0,6%) |
| Heap nativo (MB) | 4,43 (4,34–4,44) | 5,39 (5,01–5,73) | +0,96 (+22%) |
| PSS depois de navegar (MB) | 51,5 (51,4–51,6) | 52,8 (52,6–53,4) | +1,2 (+2,4%) |
| Dados do app (MB) | 4,73 | 4,73 | 0,00 (+0,1%) |
| Quadros lentos (%) | 99,0 (98,7–99,3) | 99,3 (98,7–99,3) | +0,3 (+0,3%) |
| Quadro p50 (ms) | 27 (26–27) | 27 | 0 (0%) |
| Quadro p90 (ms) | 34 | 32 | −2 (−5,9%) |
| Quadro p95 (ms) | 38 | 34 (34–36) | −4 (−11%) |
| Quadro p99 (ms) | 57 | 40 (40–57) | −17 (−30%) |
| Quadros medidos | 303 (303–304) | 305 (300–308) | +2 (+0,7%) |

Valores: mediana das rodadas, com mínimo e máximo entre parênteses. Margem de ruído: ±5% em memória, ±2 ms em tempo de quadro e ±5% no resto.

## Regressões

- Regressão: Heap nativo (MB): 4,43 (4,34–4,44) antes, 5,39 (5,01–5,73) depois, +0,96 (+22%); margem de ±5%.

![Barras: ATV-16: defeitos da tela inicial da TV](chart.svg)

## Capturas

| Tela | Antes | Depois |
| --- | --- | --- |
| Tela inicial | ![Tela inicial, antes](antes/home.png) | ![Tela inicial, depois](depois/home.png) |
| Fileiras | ![Fileiras, antes](antes/rows.png) | ![Fileiras, depois](depois/rows.png) |
| Ficha | ![Ficha, antes](antes/detail.png) | ![Ficha, depois](depois/detail.png) |
