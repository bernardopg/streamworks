# Configuration Guide

## Visão geral

Toda a configuração funcional do projeto fica em `config/`.

## Arquivos

### `config/sources.txt`
Lista de fontes diretas consumidas pelo fetch.

Formato:
```text
name|url|group|notes
```

Campos:
- `name` — identificador da fonte
- `url` — URL da playlist
- `group` — grupo lógico da fonte
- `notes` — descrição livre

Quando editar:
- adicionar/remover fontes fixas
- renomear grupos
- documentar melhor a origem de uma lista

### `config/discovery_seeds.txt`
Seeds usadas para descoberta controlada.

Formato atual:
```text
name|url|group|notes|mode
```

Campo importante:
- `mode` pode direcionar se a seed será tratada como `crawl` ou `fetch`

Quando editar:
- mudar a superfície de descoberta
- reduzir ou expandir o universo monitorado

### `config/source_allowlist.txt`
Allowlist de domínios/rotas permitidos durante a descoberta.

Quando editar:
- autorizar novas famílias de fontes
- endurecer a descoberta para evitar crawling indesejado

### `config/filters.txt`
Regex para remover placeholders, lixo e streams claramente inválidos.

Quando editar:
- entradas poluídas estão passando para `normalized.m3u`
- você quer bloquear padrões específicos

### `config/epgs.txt`
Lista de guias XMLTV/EPG que entram no cabeçalho `url-tvg` das playlists geradas.

Formato:
```text
name|url|group|notes
```

Uso:
- todas as playlists escritas pelo pipeline passam a sair com `#EXTM3U url-tvg="..."`
- o comando `./iptv kodi-addon` usa o primeiro EPG ativo como `epgPath`
- URLs comentadas ficam documentadas, mas não entram nas playlists

### `config/profiles.json`
Define os perfis temáticos gerados em `playlists/current/profiles/`.

Campos comuns por perfil:
- `slug`
- `title`
- `description`
- `sources`
- `groups`
- `include`
- `exclude`
- `prefer_validated`
- `max_entries`

Quando editar:
- criar novos recortes temáticos
- ajustar limites por perfil
- dar preferência à biblioteca validada

### `config/gui_settings.json`
Parâmetros persistidos pela GUI.

Atualmente controla:
- `update.workers`
- `update.timeout`
- `update.progress_every`
- `update.limit`
- `validate.workers`
- `validate.timeout`
- `validate.progress_every`
- `validate.limit`
- `full_validation.workers`
- `full_validation.timeout`
- `full_validation.progress_every`
- `full_validation.input`
- `control_room.host`
- `control_room.port`

Esse arquivo é atualizado automaticamente pela tela de configurações da GUI.

## Como editar com segurança

### Pela GUI

Abra:
```bash
./iptv-gui
```

Depois:
- use o card ou botão `Configurações`
- ajuste parâmetros na aba `Parâmetros`
- edite os arquivos nas abas individuais
- salve pelo próprio ambiente gráfico

### Manualmente

Você também pode editar os arquivos com seu editor preferido.

Depois de alterar:
- rode `./iptv stats` para conferir o estado atual
- rode `./iptv update` ou `./iptv validate` conforme o tipo de mudança

## Dica prática

- mudou `sources.txt` ou `discovery_seeds.txt` -> rode `update` ou `daily`
- mudou `epgs.txt` -> rode `profiles`, `normalize`, `update` ou qualquer comando que reescreva playlists
- mudou `filters.txt` -> rode `normalize` ou `update`
- mudou `profiles.json` -> rode `profiles` ou `update`
- mudou `gui_settings.json` -> reabra a GUI ou recarregue as configurações na própria janela
