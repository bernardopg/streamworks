# CAT-02 fase 2b, PR 1: sonda do índice de canais

| | Antes | Depois |
| --- | --- | --- |
| Rótulo | cat02b1-antes | cat02b1-depois |
| Alvo | tv | tv |
| Pacote | com.streamworks.android | com.streamworks.android |
| Versão | 1.24.0 (54) | 1.24.0 (54) |
| APK (sha256) | 3c5f87aa803d | 8ad6d267c63f |
| SHA do checkout | d37d115 (árvore suja) | d37d115 (árvore suja) |
| Aparelho | TVBOX, API 25 | TVBOX, API 25 |
| Aparelho físico | sim | sim |
| Build depurável | não | não |
| Medido em (UTC) | 2026-12-14T16:13:13Z | 2026-12-14T19:20:15Z |
| Rodadas | 3 | 3 |

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,83 (1,80–1,84) | 1,86 (1,83–1,86) | +0,03 (+1,8%) |
| Displayed (s) | n/d | n/d | n/d |
| Fully drawn (s) | n/d | n/d | n/d |
| Carga do catálogo (s) | 0,73 | 0,74 | +0,01 (+0,7%) |
| PSS na tela inicial (MB) | 49,4 (49,2–49,4) | 48,5 (48,5–48,9) | −0,9 (−1,7%) |
| Heap Java (MB) | 14,7 (14,5–14,8) | 14,5 (14,4–14,6) | −0,1 (−0,9%) |
| Heap nativo (MB) | 5,06 (5,03–5,33) | 5,35 (5,29–5,60) | +0,29 (+5,7%) |
| PSS depois de navegar (MB) | 53,3 (53,3–53,4) | 52,4 (52,0–52,7) | −0,9 (−1,7%) |
| Dados do app (MB) | 4,74 | 4,77 | +0,03 (+0,7%) |
| Quadros lentos (%) | 99,0 (99,0–99,3) | 99,7 (98,7–99,7) | +0,7 (+0,7%) |
| Quadro p50 (ms) | 27 | 27 (27–28) | 0 (0%) |
| Quadro p90 (ms) | 32 | 32 (32–34) | 0 (0%) |
| Quadro p95 (ms) | 36 | 34 (34–38) | −2 (−5,6%) |
| Quadro p99 (ms) | 53 (42–57) | 48 (38–57) | −5 (−9,4%) |
| Quadros medidos | 303 | 302 (300–307) | −1 (−0,3%) |

Valores: mediana das rodadas, com mínimo e máximo entre parênteses. Margem de ruído: ±5% em memória, ±2 ms em tempo de quadro e ±5% no resto.

## Regressões

- Regressão: Heap nativo (MB): 5,06 (5,03–5,33) antes, 5,35 (5,29–5,60) depois, +0,29 (+5,7%); margem de ±5%.

![Barras: CAT-02 fase 2b, PR 1: sonda do índice de canais](chart.svg)

## Capturas

| Tela | Antes | Depois |
| --- | --- | --- |
| Tela inicial | ![Tela inicial, antes](antes/home.png) | ![Tela inicial, depois](depois/home.png) |
| Fileiras | ![Fileiras, antes](antes/rows.png) | ![Fileiras, depois](depois/rows.png) |
| Ficha | ![Ficha, antes](antes/detail.png) | ![Ficha, depois](depois/detail.png) |
