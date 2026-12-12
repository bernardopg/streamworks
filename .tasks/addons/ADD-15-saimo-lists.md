---
id: ADD-15
title: "Lista do Saimo como provedor embutido: conversor do formato próprio"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S04
tags: [addons, iptv]
related_tasks: [ADD-09]
last_updated: 2026-12-12
---
## Descrição

O Saimo TV publica dois endereços estáticos que não são M3U: canais em blocos `chave: valor` (com várias fontes por canal, `Referer`/`User-Agent` por fonte e rádios à parte) e um acervo de filmes e séries fatiado por letra, com as fontes abreviadas como `base:resto`. O formulário "Sua lista ou conta" recusava os dois ("a lista não tem canais reconhecidos"). Esta tarefa cria a camada que converte o formato para os itens de `addon_lists`, de modo que o endereço entre pela UI como qualquer lista, sem passar pelo pipeline.

## Passos de implementação

- [x] `src/addon_saimo.py`: leitores de `canais.txt`, `radios.txt`, `indice.txt`, `categorias.txt`, `filmes-<letra>.txt`, `series-<letra>.txt` e `series-<letra>-<n>.txt`, só com a biblioteca padrão e sem rede (quem chama entrega o leitor de arquivos).
- [x] Várias fontes por título sem repetir o título: colunas `label` e `alts` em `items` (migração automática); o canal, o filme e a versão do episódio guardam a primeira fonte e até 7 alternativas, e `stream` devolve todas, com o rótulo (qualidade, "Dublado", "Legendado" ou o nome da fonte).
- [x] Tipo `saimo` em `POST /api/addons/lists` (`{kind: "saimo", name, url}`): aceita a raiz do endereço ou um arquivo dela; os itens vão para um arquivo temporário e a transação do banco só abre com a rede terminada.
- [x] `canais.txt` colado como lista M3U ou enviado como arquivo é reconhecido pela primeira linha útil (`canal:`).
- [x] Teto de itens por lista de 300 mil para 600 mil: o acervo do Saimo tem perto de 495 mil linhas de filme e episódio, e uma conta Xtream real passou de 320 mil (o fim da lista ficava de fora).
- [x] Hub: opção "Saimo" no formulário, rótulo "Lista do Saimo" no card.
- [x] Documentação: `docs/architecture/addons.md` e `CHANGELOG.md`.
- [ ] Android: opção "Saimo" no formulário do aparelho e conversor no modo sem servidor (`LocalListStore`). Hoje o aparelho mostra e toca a lista criada no servidor, com o rótulo "Lista M3U".

## Critérios de aceite

- [x] Os dois endereços publicados entram pelo `ListStore` de verdade e servem catálogo, ficha e streams. Conferido em 2026-12-12 num banco temporário: canais em 1 s (1.172 canais, 758 deles rádios), acervo em 52 s (32.745 filmes e 13.877 séries em 185 arquivos), pico de 39 MB de memória e banco de 235 MB.
- [x] As fontes respondem: amostra de 24 por tipo, pela primeira fonte — canais 24/24, rádios 24/24, filmes 24/24, episódios 20/24.
- [x] Fonte que o app não toca fica de fora sem derrubar o canal: DASH com `chave:` (ClearKey), base desligada (`*.invalid`) e endereço que não é `http(s)`.
- [x] Releitura que falha no meio mantém o conteúdo anterior e guarda o erro.
- [x] Testes: `tests/test_addon_saimo.py` (conversor, tipo `saimo`, reconhecimento do `canais.txt`, releitura com falha, lista sem alternativas) e `AddonListForm.test.tsx`.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, pytest 3.11 com cobertura (3.686 passed, TOTAL 99%; `addon_saimo.py` e `addon_lists.py` em 99%), Hub `lint`/`typecheck`/`test:coverage` (653 passed)/`build`, site `npm test`/`build`, `tasks_check`, `check_release_metadata` e gitleaks.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- O formato foi lido do código aberto do próprio Saimo (app Android, licença MIT): `Radios.kt`, `Vod.kt` e `VodFormato.kt`.
- Fica de fora, de propósito: o guia `epg.json`/`epg-leve.json` (formato próprio, não XMLTV), `marcas.txt` (qualidade por fonte do acervo, 5 MB), `detalhes.txt` e `colecoes.txt` (ano, nota e coleções do TMDB). Capas de filme e série também não vêm: o Saimo busca no TMDB pelo título.
- Endereços, bases e credenciais das fontes ficam fora do repositório; os testes usam arquivos sintéticos.
