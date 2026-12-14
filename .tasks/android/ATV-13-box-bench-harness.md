---
id: ATV-13
title: "Bancada da caixa: trava de aparelho, benchmark repetível e relatório antes/depois"
status: Done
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

- [x] `tools/android_device.sh lock <alvo> -- <comando>`: `flock` por aparelho (`phone`, `tv`, emulador) em `$XDG_RUNTIME_DIR`; sem a trava, `install`, `open`, `keys`, `shot`, `gfx` e `mem` recusam quando outro processo a segura, com o dono e a idade da trava na mensagem. Evidência: `tests/test_android_device_lock.py` com `adb` falso (recusa com exit 4, comando aninhado, `SIGKILL` no `lock` com o filho vivo, arquivo de dono velho, sonda concorrente, erro de uso antes da trava).
- [x] `tools/android_bench.sh <alvo> <rótulo>`: N aberturas a frio (`am start -W`, `Displayed`, `Fully drawn`), PSS e heap Java ociosos, tempo de `cache_loaded`, `gfxinfo` na sequência de teclas do plano e capturas das telas do roteiro; saída em JSON com SHA, versão, aparelho e hora. Evidência: `tests/test_android_bench.py` roda o script inteiro contra um `adb` falso; primeira rodada na caixa em 2026-12-13 (ver Notas). As capturas cobrem tela inicial, fileiras e ficha; busca, player e configurações seguem manuais.
- [x] `tools/android_bench_report.py <antes.json> <depois.json>`: tabela Markdown, gráficos SVG de barras e página HTML com as capturas lado a lado. Evidência: `tests/test_android_bench.py` (valores da tabela, SVG bem formado, regressões, medição que some no depois, capturas copiadas para o relatório, escape do Markdown, entrada inválida).
- [x] Mais quadros por rodada: a sequência atual rende ~40 quadros; repetir até passar de 300 para o percentual de quadros lentos valer. Evidência: `--min-frames` (padrão 300, teto de 40 repetições); na caixa, ~305 quadros em 25 repetições.
- [x] Testes: `shellcheck`, e `pytest` do relatório com dois JSON sintéticos. Evidência: `shellcheck` 0.12.0 com exit 0 em `tools/*.sh`; `tests/test_android_bench.py` e `tests/test_android_device_lock.py` com `-W error`.
- [x] Skill `streamworks-android-devices` e `AGENTS.md` com a regra da trava. Evidência: seções "Trava: um dono por aparelho" e "Bancada antes/depois" na skill, "Trava dos aparelhos" em `docs/platforms/android-delivery.md`; `tools/check_agent_instructions.py` com exit 0.

## Critérios de aceite

- [x] Dois `android_bench.sh tv` simultâneos: o segundo recusa sem tocar na caixa. Na caixa, 2026-12-13: com a bancada rodando, a segunda bancada e `keys tv down` saíram com exit 4 e o pid do dono na mensagem.
- [x] Rodar a bancada duas vezes no mesmo build dá PSS dentro de ±5% e p50/p90 dentro de ±2 ms. Na caixa, 2026-12-13, 3 rodadas cada: PSS 139 e 139 MB (+0,1%), p50 27 e 27 ms, p90 32 e 32 ms.
- [x] A linha de base da caixa é refeita pela bancada e publicada em `android-benchmarks.md` com o relatório do script. (O critério original pedia reproduzir o relatório de 2026-12-13 a partir dos JSON; aquela medição foi manual e não deixou JSON.)
- [x] Nenhum host, URL de fonte, token ou serial no JSON versionado ou no relatório. Teste com `adb` falso que planta serial, IP e URL nas saídas; QA repetiu com outro stub; conferido no `bench.json` real da caixa.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `shellcheck` 0.12.0, `ruff check`, `ruff format --check`, `mypy src`, `pytest` completo (99,40%), `check_agent_instructions`, `tasks_check`, site `npm test` e `build`.
- [x] Merge no `main` com o `CI ok` verde. PR #167, merge `1d472f6`.

## Notas

2026-12-13, primeira rodada na caixa (testador, com a trava; release 1.24.0,
`git_sha` do JSON `7781042`, que é o HEAD do checkout): 3 rodadas, PSS de 142
a 144 MB, abertura a frio de 1829 a 1861 ms, p50 de 19 a 20 ms, cerca de 305
quadros em 25 repetições da sequência, `catalog_load_ms` 10590 e `files_kb`
154540 (lidos por `su`). `displayed_ms` e `fully_drawn_ms` saíram `null`: a
ROM não grava as linhas INFO do `ActivityManager`; fica assim. `screencap` em
arquivo + `adb pull` deu PNG válido.

2026-12-13, depois da revisão e do QA (um achado alto, sete médios, corrigidos
na segunda rodada de código), conferido na caixa com a trava:

- a sequência num `input keyevent` só, `su -c '<comando>'` numa string e a
  leitura de `flags=[...]` funcionam;
- o toybox do Android 7 não tem `sha256sum`: o hash do APK passou a ser
  calculado na máquina depois de um `adb pull`, e bateu com o do APK da
  release 1.24.0;
- `flock -w 0.3` falhava no locale pt_BR ("valor de inacção inválido"), só
  visto na caixa porque os testes rodavam sem locale; corrigido com
  `LC_ALL=C` e teste de regressão;
- com a sequência enviada de uma vez as teclas chegam mais rápido, e o tempo
  de quadro medido sobe de 19 para 27 ms (p50) e de 22 para 32 ms (p90). A
  linha de base da bancada é a nova; a de 2026-12-13 não se compara com ela.

O modo de reprodução (`--play`) saiu desta tarefa: abrir uma URL de teste
pede uma entrada no app, que é código de produto. Foi para a
[ATV-08](ATV-08-weak-hw-playback.md). O `--play` grava só `"playback": null`.

Decisões:

- A trava vale por apelido de alvo (`phone`, `tv`, `emulator`), não por
  serial. `tv` ou `phone` resolvidos para o emulador usam a trava do alvo;
  `emulator up|down` usam a trava `emulator`.
- Quem trabalha segura a trava: o comando herda o descritor (7, 8 ou 9,
  um por alvo) e a bancada o abre no próprio processo. Todo `adb` roda sem
  esses descritores, para o servidor do `adb` não herdar a trava.
- Estar dentro da trava se prova pelo descritor herdado, não por variável de
  ambiente.
- O arquivo do dono guarda pid, início e nome do programa; nunca argumentos.
- O `adb` cru e o `agent-device` não passam pela trava; a regra para eles
  está na skill.
- As saídas cruas do `adb` ficam em diretório temporário e são apagadas: só o
  `bench.json` e as capturas vão para `--out`.
- A trava sob `dash` (o `sh` do CI) foi conferida à mão com
  `docker run --rm --network none -v "$PWD/tools:/tools:ro" debian:trixie sh -c '...'`
  chamando `/tools/android_device.sh lock tv -- ...` com um `adb` falso; os
  testes do `pytest` rodam com o `sh` da máquina.
