---
id: ADD-19
title: "Listas compactadas e outros formatos de playlist"
status: Done
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S05
tags: [addons, iptv]
related_tasks: [ADD-09, ADD-15, ADD-22]
last_updated: 2026-12-12
---
## Descrição

"Sua lista ou conta" aceita M3U em texto e, desde a ADD-15, o formato do Saimo. Outras formas comuns de publicar a mesma coisa são recusadas com "a lista não tem canais reconhecidos": M3U compactado (`.m3u.gz`, comum em listas grandes), XSPF, PLS, JSON de canais (formato do iptv-org: `channels.json` + `streams.json`) e bouquets Enigma2.

## Passos de implementação

- [x] Reconhecimento pelo começo do arquivo (como o `canais.txt` do Saimo), não pela extensão nem pelo `Content-Type`. `addon_list_formats.sniff`, chamado no `ListStore._store`.
- [x] Gzip: descompressão em streaming, com o teto de tamanho valendo para o conteúdo aberto (bomba de compressão recusada). `gunzip` com `zlib.decompressobj` e `max_length`; gzip dentro de gzip, truncado e corrompido também são recusados.
- [x] XSPF (`<track><location>`/`<title>`/`<image>`) e PLS (`FileN`/`TitleN`), com leitor XML que não resolve entidade externa. `XMLPullParser` alimentado em blocos; `DOCTYPE` ou `ENTITY` recusa o documento antes do leitor, mesmo partido entre dois blocos.
- [x] JSON de canais: lista de objetos com `name`/`url`/`logo`/`group`, lida em streaming. `parse_json` com `raw_decode` objeto a objeto (teto de 256 KB por objeto) e decodificador UTF-8 incremental; `referrer` e `user_agent` viram cabeçalhos do stream.
- [x] Mensagem de erro que diz qual formato foi reconhecido e por que nada entrou. "a lista XSPF não tem entradas com nome e URL http(s)", "lista XSPF com XML inválido", "lista JSON precisa ser uma lista de objetos" e as do gzip.

## Critérios de aceite

- [x] Um arquivo sintético de cada formato entra e serve catálogo e stream. Por envio em `tests/test_addon_list_formats.py`; URL e envio passam pelo mesmo `_store`. Tocar no player não foi conferido: o stream sai no mesmo formato das listas M3U.
- [x] Gzip que abre acima do limite é recusado sem encher o disco nem a memória. `test_gzip_bomb_truncated_and_nested_are_refused`: 4 MB de bomba em menos de 16 KB, recusada em 64 KB.
- [x] XML com entidade externa ou expansão exponencial é recusado. `test_xspf_with_doctype_or_entity_is_refused` e `test_xspf_doctype_split_between_chunks_is_still_refused`.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, pytest 3.11 com cobertura (3.748 passed, TOTAL 99%; `addon_list_formats.py` em 99%), Hub `lint`/`typecheck`/`test:coverage` (654 passed)/`build`, site `npm test`/`build`, `tasks_check`.
- [x] Merge no `main` com o `CI ok` verde. PR #147 (`1e4b1cf`), `CI ok` verde. Conferido pelo formulário do Hub em 2026-12-12: M3U, `.gz`, PLS, XSPF e JSON entram; arquivo inválido é recusado.

## Notas

- Os mesmos formatos no Android sem servidor (`LocalListStore`) ficaram na ADD-22.
- Bouquet Enigma2 só entra se houver demanda: o formato referencia serviços do receptor, não URLs, na maior parte dos casos.
