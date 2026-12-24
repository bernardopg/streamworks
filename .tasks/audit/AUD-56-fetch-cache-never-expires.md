---
id: AUD-56
title: "Cache de fonte não expira para uma fonte que continua vazia"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fetch]
related_tasks: [AUD-52, AUD-51]
last_updated: 2026-12-24
---
## Descrição

**Nível: Alto.** Quando o fetch de uma fonte falha, `_recover_failed_fetch` (`src/iptv_pipeline.py`) procura o raw bom mais recente da fonte em dias anteriores com `_newest_cached_raw` e o copia para o raw do dia. A janela de `IPTV_FETCH_MIRROR_MAX_AGE_DAYS` (7 dias) existe para que uma fonte fora do ar saia do catálogo e entre na quarentena depois de uma semana (D6).

A cópia recuperada vai para o diretório do dia, com o nome do dia. No dia seguinte, `_newest_cached_raw` acha essa cópia como se fosse um download bom de ontem, e a janela recomeça a cada daily. Uma fonte que continua vazia entra no catálogo indefinidamente com os dados do último download real, sem nunca chegar à quarentena.

### Evidência

- 2026-12-15: a fonte esvaziada (HTTP 200 só com `#EXTM3U`) foi recuperada no daily manual `c208589e` como "cache reutilizado de 2026-12-14" [M].
- 2026-12-16: o daily `46d08b0f` recuperou a mesma fonte como "cache reutilizado de 2026-12-15". O raw de 2026-12-15 dessa fonte é a cópia feita na véspera; o último download real é de 2026-12-14 [M].
- 2026-12-16, daily manual `a5bddcb1`: de novo "cache reutilizado de 2026-12-15", agora a cópia de uma cópia [M].
- Código: `_recover_failed_fetch` faz `shutil.copyfile(cached, target)` com `target` no raw do dia, e `_newest_cached_raw` só olha o nome do diretório do dia para aplicar a janela [M].

### Impacto

A trava D6 não funciona para uma fonte que fica fora do ar: o catálogo segue servindo os streams do último download real por semanas, os streams envelhecem sem que a fonte apareça como indisponível, e a quarentena e o source-health não a veem. A correção do #197 (playlist sem entrada conta como falha) tornou esse caminho comum: toda fonte esvaziada cai nele.

### Abordagem correta

A cópia recuperada guarda o dia de origem do download real, e a janela vale para esse dia, não para o diretório onde a cópia está. Duas formas, a escolher na implementação:

1. Arquivo ao lado da cópia (`<fonte>.m3u.origin`, com o dia do download real); `_newest_cached_raw` lê a origem quando existir e aplica a janela a ela. Recuperar de uma cópia propaga a origem original.
2. `_newest_cached_raw` ignora raw que foi recuperado (o manifesto do fetch daquele dia tem `recovered_from`) e só aceita downloads reais.

Nas duas, o detalhe do fetch passa a dizer o dia do download real ("cache reutilizado de 2026-12-14"), e depois de 7 dias a fonte cai no aviso de "cache … excede 7 dias e foi descartado" como já acontece para cache velho.

## Passos de implementação

- [x] Escolher entre a origem ao lado da cópia e ignorar raw recuperado; registrar o motivo nas Notas.
- [x] `_recover_failed_fetch` grava (ou propaga) o dia de origem do download real (`_copy_cached_raw`, também no `_recover_backoff_fetch`).
- [x] `_newest_cached_raw` aplica a janela ao dia de origem e, entre candidatos, prefere o dado mais novo (origem), não a pasta mais nova.
- [x] Detalhe do fetch (`fetch.tsv`, `recovered_from`) mostra o dia do download real, e o aviso de cache expirado também.
- [x] Conferir que a retenção do raw (`retention`) não apaga o arquivo de origem antes da cópia, ou que a cópia continua válida sozinha: a cópia é um arquivo completo e o `.origin` guarda só o dia; apagar a pasta do download real não muda nada.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real.

- [x] Teste: fonte vazia por 8 dias seguidos, com recuperação a cada dia, fica sem cache no oitavo dia e gera o aviso de cache expirado (`test_recovery_window_counts_from_the_real_download`).
- [x] Teste: recuperar de uma cópia recuperada mantém o dia de origem do download real (mesmo teste, a cada dia, e `test_backoff_recovery_records_the_real_download_day`).
- [x] Teste: fonte que volta a baixar normalmente depois de uma recuperação reinicia a janela a partir do download novo (`test_real_download_after_recovery_restarts_the_window`).

### Verificação em produção

- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.
- [x] Nos dois dailies seguintes ao merge, a cópia da fonte esvaziada ganha `.origin` e o detalhe do fetch repete o mesmo dia de origem nos dois, em vez de avançar um dia por run. Primeiro daily conferido: 2026-12-17 (`57be9149`, origem 2026-12-16); o de 2026-12-18 repetiu 2026-12-16 nas duas fontes.

## Notas

- 2026-12-16: achado na conferência do daily `46d08b0f`. Registro em [BUGS.md](../testing/BUGS.md), "Fonte esvaziada derrubou 85% do catálogo publicado pelo daily". Se a fonte continuar vazia, a janela real de 7 dias a partir de 2026-12-14 acaba em 2026-12-21; até a correção, ela segue no catálogo depois disso.
- 2026-12-16: escolhida a origem ao lado da cópia (`<fonte>.m3u.origin`, só o dia). Ela não depende do manifesto do fetch de outro dia, que é reescrito a cada run do mesmo dia, nem de a pasta do download real ainda existir. O merge só lê `*.m3u` e o fetch apaga o raw do dia no início, então o arquivo não vaza para outra etapa nem sobra de um run anterior. As cópias feitas antes da correção não têm `.origin` e valem como download do dia da pasta: a fonte esvaziada conta a partir de 2026-12-16 e sai do catálogo no daily de 2026-12-24, se continuar vazia.
- 2026-12-16: merge do PR #209 (`8f2fb71`) com o `CI ok` verde; gates locais com exit 0 (pytest completo com 4.035 testes e 99,41%, ruff, mypy, `tasks_check`, site, gitleaks). Falta só a conferência dos dailies de 2026-12-17 e 2026-12-18.
- 2026-12-17, primeiro daily depois do merge (`57be9149`): as duas fontes recuperadas do cache (de 161 ok e 2 `recovered`) têm `<fonte>.m3u.origin` com `2026-12-16` ao lado da cópia em `data/raw/2026-12-17/`, e o `fetch.tsv` diz `cache reutilizado de 2026-12-16` nas duas. No daily de 2026-12-16 o detalhe era `cache reutilizado de 2026-12-15`: as cópias antigas, sem `.origin`, valeram pelo dia da pasta, como previsto. Falta o daily de 2026-12-18, que deve repetir `2026-12-16`.
- 2026-12-24: fechada. As cópias de 2026-12-18, 2026-12-19 e 2026-12-23 têm a mesma origem, 2026-12-16, nas duas fontes. O aviso de fonte grande esvaziada, no mesmo dia e com o prazo do cache, entrou no PR #245.
