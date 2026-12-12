---
id: ADD-19
title: "Listas compactadas e outros formatos de playlist"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S05
tags: [addons, iptv]
related_tasks: [ADD-09, ADD-15]
last_updated: 2026-12-12
---
## Descrição

"Sua lista ou conta" aceita M3U em texto e, desde a ADD-15, o formato do Saimo. Outras formas comuns de publicar a mesma coisa são recusadas com "a lista não tem canais reconhecidos": M3U compactado (`.m3u.gz`, comum em listas grandes), XSPF, PLS, JSON de canais (formato do iptv-org: `channels.json` + `streams.json`) e bouquets Enigma2.

## Passos de implementação

- [ ] Reconhecimento pelo começo do arquivo (como o `canais.txt` do Saimo), não pela extensão nem pelo `Content-Type`.
- [ ] Gzip: descompressão em streaming, com o teto de tamanho valendo para o conteúdo aberto (bomba de compressão recusada).
- [ ] XSPF (`<track><location>`/`<title>`/`<image>`) e PLS (`FileN`/`TitleN`), com leitor XML que não resolve entidade externa.
- [ ] JSON de canais: lista de objetos com `name`/`url`/`logo`/`group`, lida em streaming.
- [ ] Mensagem de erro que diz qual formato foi reconhecido e por que nada entrou.
- [ ] Android sem servidor: os mesmos formatos no `LocalListStore`.

## Critérios de aceite

- [ ] Um arquivo sintético de cada formato entra por URL e por envio, e um canal de cada toca.
- [ ] Gzip que abre acima do limite é recusado sem encher o disco nem a memória.
- [ ] XML com entidade externa ou expansão exponencial é recusado.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Bouquet Enigma2 só entra se houver demanda: o formato referencia serviços do receptor, não URLs, na maior parte dos casos.
