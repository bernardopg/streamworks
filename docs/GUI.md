# GUI Guide

## Objetivo da GUI

A GUI `./iptv-gui` é a mesa de operação local do projeto.

Ela serve para:
- disparar as rotinas mais importantes sem decorar comandos
- acompanhar logs em tempo real
- ver métricas consolidadas do workspace
- iniciar o control room web
- abrir mpv/Kodi
- editar parâmetros e arquivos de configuração no ambiente gráfico

## O que mudou

### 1. Barra de rolagem na coluna lateral
A coluna da esquerda agora é rolável.

Isso resolve o problema em que parte dos cards e atalhos ficava fora da área visível quando a janela não comportava todo o conteúdo.

Agora você pode:
- ver todos os cards da sidebar
- alcançar os atalhos do rodapé
- continuar usando a interface mesmo em janelas menores

### 2. Card `Full validation`
Foi adicionado um card específico para a validação completa, com lock e log dedicado.

Útil para:
- testes mais controlados
- comparação entre parâmetros
- rastreamento de execuções mais pesadas

### 3. Janela de configurações gráficas
A GUI agora abre uma janela própria para ajustes.

Ela tem duas categorias principais:

#### Aba `Parâmetros`
Permite editar:
- workers, timeout, progress e limit do `update`
- workers, timeout, progress e limit do `validate`
- workers, timeout, progress e input do `full-validation`
- host e porta do `control room`

Também possui presets prontos, calibrados conforme o hardware detectado:
- `Econômico`
- `Rápido`
- `Balanceado`
- `Agressivo`
- `Laboratório`
- `Overnight`

Esses dados ficam salvos em:
- `config/gui_settings.json`

Também é possível:
- exportar um bundle com `gui_settings.json` + arquivos de `config/`
- importar esse bundle de volta pela GUI

#### Aba `Automação`
Permite configurar no ambiente gráfico:
- timer `systemd --user`
- entrada `crontab`
- status real do que já está instalado
- preview do conteúdo que será gravado
- instalação e remoção de automação

#### Aba `Snapshots`
Permite:
- capturar snapshots internos do dashboard atual
- listar snapshots anteriores
- abrir comparador visual entre os 2 snapshots mais recentes

#### Abas de arquivos editáveis
Você pode editar diretamente pela GUI:
- `sources.txt`
- `discovery_seeds.txt`
- `source_allowlist.txt`
- `filters.txt`
- `epgs.txt`
- `profiles.json`

## Como usar

### Abrir a GUI
```bash
cd /home/bitter/iptv
./iptv-gui
```

### Abrir as configurações
Na sidebar, use:
- o card `Configurações gráficas`
ou
- o botão `Configurações` no rodapé

### Salvar parâmetros
Na aba `Parâmetros`:
1. altere os valores
2. clique em `Salvar ajustes`
3. a GUI grava `config/gui_settings.json`

### Editar arquivos de config
1. abra a aba do arquivo desejado
2. edite o conteúdo
3. clique em `Salvar`

Se o arquivo for JSON, a GUI valida antes de gravar.

## Relação entre GUI e CLI

A GUI não substitui a CLI; ela dispara os mesmos helpers internos.

Atalhos adicionais:
- `Ctrl+,` abre Configurações
- `F5` executa `update`
- `F6` executa `validate`

Mapeamento principal:
- `Update lists` -> `./iptv update`
- `Validate streams` -> `./iptv validate`
- `Full validation` -> `./iptv full-validation`
- `Daily refresh` -> `./iptv daily`
- `Rebuild dashboard` -> `./iptv dashboard`
- `Stats (JSON)` -> `./iptv stats`

## Observações práticas

- se mudar host/porta do control room com o servidor já aberto, reinicie o servidor pela GUI para aplicar
- o painel de log continua com rolagem própria
- as métricas da área direita continuam sendo lidas de `data/dashboard/latest.json`
- a janela de configurações foi pensada para teste fino sem precisar sair do fluxo gráfico
- o ícone do app fica em `assets/iptv-control-room.png`
- o launcher desktop gerado no repositório é `iptv-control-room.desktop`
