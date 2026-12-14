# Bancada Android: cat02b3-antes contra cat02b3-depois

| | Antes | Depois |
| --- | --- | --- |
| Rótulo | cat02b3-antes | cat02b3-depois |
| Alvo | tv | tv |
| Pacote | com.streamworks.android | com.streamworks.android |
| Versão | 1.24.0 (54) | 1.24.0 (54) |
| APK (sha256) | b83a864a1d08 | 4060a645e0fb |
| SHA do checkout | 8705bf6 (árvore suja) | 8705bf6 (árvore suja) |
| Aparelho | TVBOX, API 25 | TVBOX, API 25 |
| Aparelho físico | sim | sim |
| Build depurável | não | não |
| Medido em (UTC) | 2026-12-14T21:25:56Z | 2026-12-14T21:42:45Z |
| Rodadas | 3 | 3 |

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,86 (1,86–1,87) | 1,67 (1,64–1,69) | −0,20 (−11%) |
| Displayed (s) | n/d | n/d | n/d |
| Fully drawn (s) | n/d | n/d | n/d |
| Carga do catálogo (s) | 0,80 | 0,97 | +0,17 (+21%) |
| PSS na tela inicial (MB) | 48,6 (48,5–49,3) | 39,8 (39,5–40,0) | −8,8 (−18%) |
| Heap Java (MB) | 14,8 (14,6–15,1) | 15,6 (15,5–16,0) | +0,8 (+5,5%) |
| Heap nativo (MB) | 4,95 (4,89–5,32) | 5,62 (5,58–5,77) | +0,67 (+14%) |
| PSS depois de navegar (MB) | 53,0 (52,8–53,2) | 44,0 (43,9–44,1) | −9,0 (−17%) |
| Dados do app (MB) | 4,79 | 4,79 | 0,00 (+0,1%) |
| Quadros lentos (%) | 98,7 (98,7–99,0) | 100,0 | +1,3 (+1,3%) |
| Quadro p50 (ms) | 27 | 38 | +11 (+41%) |
| Quadro p90 (ms) | 32 | 57 | +25 (+78%) |
| Quadro p95 (ms) | 34 (32–36) | 69 (65–69) | +35 (+103%) |
| Quadro p99 (ms) | 53 (42–57) | 129 (117–150) | +76 (+143%) |
| Quadros medidos | 305 (300–308) | 306 (300–310) | +1 (+0,3%) |

Valores: mediana das rodadas, com mínimo e máximo entre parênteses. Margem de ruído: ±5% em memória, ±2 ms em tempo de quadro e ±5% no resto.

## Regressões

- Regressão: Carga do catálogo (s): 0,80 antes, 0,97 depois, +0,17 (+21%); margem de ±5%.
- Regressão: Heap Java (MB): 14,8 (14,6–15,1) antes, 15,6 (15,5–16,0) depois, +0,8 (+5,5%); margem de ±5%.
- Regressão: Heap nativo (MB): 4,95 (4,89–5,32) antes, 5,62 (5,58–5,77) depois, +0,67 (+14%); margem de ±5%.
- Regressão: Quadro p50 (ms): 27 antes, 38 depois, +11 (+41%); margem de ±2 ms.
- Regressão: Quadro p90 (ms): 32 antes, 57 depois, +25 (+78%); margem de ±2 ms.
- Regressão: Quadro p95 (ms): 34 (32–36) antes, 69 (65–69) depois, +35 (+103%); margem de ±2 ms.
- Regressão: Quadro p99 (ms): 53 (42–57) antes, 129 (117–150) depois, +76 (+143%); margem de ±2 ms.

![Barras: Bancada Android: cat02b3-antes contra cat02b3-depois](chart.svg)
