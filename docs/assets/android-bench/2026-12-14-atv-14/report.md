# ATV-14: catálogo completo contra recorte do Brasil

| | Antes | Depois |
| --- | --- | --- |
| Rótulo | atv14-todos | atv14-brasil |
| Alvo | tv | tv |
| Pacote | com.streamworks.android | com.streamworks.android |
| Versão | 1.24.0 (54) | 1.24.0 (54) |
| APK (sha256) | 4141c9e9a7f2 | 4141c9e9a7f2 |
| SHA do checkout | dc99588 (árvore suja) | b422caf (árvore suja) |
| Aparelho | TVBOX, API 25 | TVBOX, API 25 |
| Aparelho físico | sim | sim |
| Build depurável | não | não |
| Medido em (UTC) | 2026-12-14T03:44:44Z | 2026-12-14T09:04:25Z |
| Rodadas | 3 | 3 |

| Métrica | Antes | Depois | Diferença |
| --- | --- | --- | --- |
| Abertura a frio (s) | 1,84 (1,83–1,86) | 1,82 (1,81–1,83) | −0,02 (−1,2%) |
| Displayed (s) | n/d | n/d | n/d |
| Fully drawn (s) | n/d | n/d | n/d |
| Carga do catálogo (s) | 10,59 | 0,74 | −9,86 (−93%) |
| PSS na tela inicial (MB) | 138,8 (137,2–140,9) | 47,3 (47,1–47,4) | −91,5 (−66%) |
| Heap Java (MB) | 102,7 (102,4–102,7) | 14,3 (14,2–14,4) | −88,3 (−86%) |
| Heap nativo (MB) | 5,48 (4,47–7,71) | 4,43 (4,34–4,44) | −1,05 (−19%) |
| PSS depois de navegar (MB) | 146,7 (146,7–146,7) | 51,5 (51,4–51,6) | −95,1 (−65%) |
| Dados do app (MB) | 79,42 | 4,73 | −74,70 (−94%) |
| Quadros lentos (%) | 99,7 (99,3–99,7) | 99,0 (98,7–99,3) | −0,7 (−0,7%) |
| Quadro p50 (ms) | 27 (26–27) | 27 (26–27) | 0 (0%) |
| Quadro p90 (ms) | 32 (32–34) | 34 | +2 (+6,2%) |
| Quadro p95 (ms) | 36 (34–38) | 38 | +2 (+5,6%) |
| Quadro p99 (ms) | 57 | 57 | 0 (0%) |
| Quadros medidos | 302 (301–303) | 303 (303–304) | +1 (+0,3%) |

Valores: mediana das rodadas, com mínimo e máximo entre parênteses. Margem de ruído: ±5% em memória, ±2 ms em tempo de quadro e ±5% no resto.

Atenção: Mesmo APK no antes e no depois (sha256 igual): a diferença não vem do build.

## Regressões

Nenhuma métrica piorou além da margem de ruído.

![Barras: ATV-14: catálogo completo contra recorte do Brasil](chart.svg)

## Capturas

| Tela | Antes | Depois |
| --- | --- | --- |
| Tela inicial | ![Tela inicial, antes](antes/home.png) | ![Tela inicial, depois](depois/home.png) |
| Fileiras | ![Fileiras, antes](antes/rows.png) | ![Fileiras, depois](depois/rows.png) |
| Ficha | ![Ficha, antes](antes/detail.png) | ![Ficha, depois](depois/detail.png) |
