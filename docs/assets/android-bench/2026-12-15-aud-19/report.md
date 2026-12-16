# Bancada Android: antes contra depois

| | Antes | Depois |
| --- | --- | --- |
| Rótulo | antes | depois |
| Alvo | tv | tv |
| Pacote | com.streamworks.android | com.streamworks.android |
| Versão | 1.25.1 (56) | 1.25.1 (56) |
| APK (sha256) | 356e8fea4667 | d2607f3c0a4a |
| SHA do checkout | 59dfd38 (árvore suja) | 59dfd38 (árvore suja) |
| Aparelho | TVBOX, API 25 | TVBOX, API 25 |
| Aparelho físico | sim | sim |
| Build depurável | não | não |
| Medido em (UTC) | 2026-12-16T02:19:12Z | 2026-12-16T02:42:18Z |
| Rodadas | 3 | 3 |

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,79 (1,79–1,95) | 1,80 (1,79–1,85) | +0,01 (+0,7%) |
| Displayed (s) | n/d | n/d | n/d |
| Fully drawn (s) | n/d | n/d | n/d |
| Carga do catálogo (s) | 0,69 | 0,67 | −0,02 (−3,2%) |
| PSS na tela inicial (MB) | 50,4 (50,1–52,5) | 51,4 (50,7–51,5) | +1,0 (+2,0%) |
| Heap Java (MB) | 15,2 (15,1–16,4) | 15,2 (15,1–15,3) | 0,0 (0%) |
| Heap nativo (MB) | 5,48 (5,38–5,62) | 5,57 (4,98–5,64) | +0,09 (+1,6%) |
| PSS depois de navegar (MB) | 53,8 (53,4–54,1) | 54,5 (54,1–55,1) | +0,7 (+1,3%) |
| Dados do app (MB) | 4,59 | 4,59 | 0,00 (+0,1%) |
| Quadros lentos (%) | 100,0 (98,7–100,0) | 99,0 (98,7–99,0) | −1,0 (−1,0%) |
| Quadro p50 (ms) | 27 (27–28) | 27 | 0 (0%) |
| Quadro p90 (ms) | 34 (32–34) | 34 (32–36) | 0 (0%) |
| Quadro p95 (ms) | 38 (36–40) | 38 (36–38) | 0 (0%) |
| Quadro p99 (ms) | 57 | 57 (38–57) | 0 (0%) |
| Quadros medidos | 302 (300–302) | 304 (300–306) | +2 (+0,7%) |

Valores: mediana das rodadas, com mínimo e máximo entre parênteses. Margem de ruído: ±5% em memória, ±2 ms em tempo de quadro e ±5% no resto.

## Regressões

Nenhuma métrica piorou além da margem de ruído.

![Barras: Bancada Android: antes contra depois](chart.svg)

## Capturas

| Tela | Antes | Depois |
| --- | --- | --- |
| Tela inicial | ![Tela inicial, antes](antes/home.png) | ![Tela inicial, depois](depois/home.png) |
| Fileiras | ![Fileiras, antes](antes/rows.png) | ![Fileiras, depois](depois/rows.png) |
| Ficha | ![Ficha, antes](antes/detail.png) | ![Ficha, depois](depois/detail.png) |
