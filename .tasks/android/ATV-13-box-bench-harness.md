---
id: ATV-13
title: "Bancada da caixa: trava de aparelho, benchmark repetível e relatório antes/depois"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S02
tags: [android, tv, testing, performance, process]
related_tasks: [ATV-09, UX-01, UX-10]
last_updated: 2026-12-13
---
## Descrição

Toda tarefa do M4 passa a registrar o antes e o depois na caixa de
referência (processo em
[android-delivery.md](../../docs/platforms/android-delivery.md)). Em
2026-12-13 a medição foi feita com scripts soltos, fora do repositório: três
aberturas a frio, PSS, `gfxinfo` na sequência de teclas do plano e capturas.
Falta versionar isso, impedir que dois agentes usem a caixa ao mesmo tempo e
gerar o relatório com gráficos.

A linha de base de 2026-12-13 está em
[android-benchmarks.md](../../docs/platforms/android-benchmarks.md).

## Passos de implementação

- [ ] `tools/android_device.sh lock <alvo> -- <comando>`: `flock` por aparelho (`phone`, `tv`, emulador) em `$XDG_RUNTIME_DIR`; sem a trava, `install`, `open`, `keys`, `shot`, `gfx` e `mem` recusam quando outro processo a segura, com o dono e a idade da trava na mensagem.
- [ ] `tools/android_bench.sh <alvo> <rótulo>`: N aberturas a frio (`am start -W`, `Displayed`, `Fully drawn`), PSS e heap Java ociosos, tempo de `cache_loaded`, `gfxinfo` na sequência de teclas do plano e capturas das telas do roteiro; saída em JSON com SHA, versão, aparelho e hora.
- [ ] Modo de reprodução: URL de teste sintética (HLS e MPEG-TS servidos da máquina de desenvolvimento), tempo até o primeiro quadro (`first_ready_ms` do diagnóstico), decodificador e quadros perdidos.
- [ ] `tools/android_bench_report.py <antes.json> <depois.json>`: tabela Markdown, gráficos SVG de barras e página HTML com as capturas lado a lado.
- [ ] Mais quadros por rodada: a sequência atual rende ~40 quadros; repetir até passar de 300 para o percentual de quadros lentos valer.
- [ ] Testes: `shellcheck`, e `pytest` do relatório com dois JSON sintéticos.
- [ ] Skill `streamworks-android-devices` e `AGENTS.md` com a regra da trava.

## Critérios de aceite

- [ ] Dois `android_bench.sh tv` simultâneos: o segundo recusa sem tocar na caixa.
- [ ] Rodar a bancada duas vezes no mesmo build dá PSS dentro de ±5% e p50/p90 dentro de ±2 ms.
- [ ] O relatório de 2026-12-13 (catálogo completo contra recorte do Brasil) é reproduzido pelo script a partir dos JSON.
- [ ] Nenhum host, URL de fonte, token ou serial no JSON versionado ou no relatório.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.
