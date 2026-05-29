# Interface Gráfica (GUI)

## Visão geral

```bash
cd /home/bitter/iptv
./iptv-gui
```

A GUI é a mesa de operação do workspace. Dispara qualquer rotina com um clique, acompanha logs em tempo real, mostra métricas do workspace e edita arquivos de configuração — tudo sem precisar decorar comandos.

---

## Layout

```
┌─────────────────────────────────────────────────────────────┐
│  IPTV Control Room                              [métricas]  │
├──────────────┬──────────────────────────────────────────────┤
│              │                                              │
│   Sidebar    │   Painel de log / conteúdo                  │
│   (ações)    │                                              │
│              │                                              │
├──────────────┴──────────────────────────────────────────────┤
│  [status servidor]              [barra de progresso] [ações]│
└─────────────────────────────────────────────────────────────┘
```

A sidebar é rolável — todos os cards ficam acessíveis mesmo em janelas menores.

---

## Ações disponíveis na sidebar

| Card / Botão               | Equivalente CLI          |
| -------------------------- | ------------------------ |
| `Atualizar listas`         | `./iptv update`          |
| `Validar streams`          | `./iptv validate`        |
| `Validação completa`       | `./iptv full-validation` |
| `Rotina diária`            | `./iptv daily`           |
| `Regerar dashboard`        | `./iptv dashboard`       |
| `Stats (JSON)`             | `./iptv stats`           |
| `Iniciar web control room` | `./iptv control-room`    |
| `Abrir Kodi`               | `./iptv kodi-setup`      |
| `Configurações`            | —                        |

---

## Atalhos de teclado

| Atalho   | Ação                          |
| -------- | ----------------------------- |
| `F1`     | Abrir ajuda de atalhos        |
| `F5`     | Atualizar listas              |
| `F6`     | Validar streams               |
| `F7`     | Validação completa            |
| `F8`     | Rotina diária                 |
| `Escape` | Cancelar tarefa em execução   |
| `Ctrl+O` | Abrir URL no player externo   |
| `Ctrl+,` | Abrir janela de configurações |

---

## Janela de configurações

Abra com `Ctrl+,` ou pelo card `Configurações` na sidebar.

### Aba Parâmetros

Edita os parâmetros de execução de cada comando:

| Seção              | Parâmetros                              |
| ------------------ | --------------------------------------- |
| Atualizar listas   | workers, timeout, progress_every, limit |
| Validar streams    | workers, timeout, progress_every, limit |
| Validação completa | workers, timeout, progress_every, input |
| Control room       | host, porta                             |

Também inclui:

| Seção             | Parâmetros                                                        |
| ----------------- | ----------------------------------------------------------------- |
| Tema              | `dark` ou `light` (salva em `config/gui_settings.json`)           |
| Proxy / VPN / Tor | `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` para subprocessos pesados |

#### Presets de performance

Calibrados automaticamente para o hardware detectado (CPUs + RAM):

| Preset        | Perfil de uso                                                      |
| ------------- | ------------------------------------------------------------------ |
| `Econômico`   | Máquina fraca ou pouca banda — baixa concorrência, timeouts curtos |
| `Rápido`      | Uso cotidiano com recursos limitados                               |
| `Balanceado`  | Padrão recomendado para uso geral                                  |
| `Agressivo`   | Hardware bom — alta concorrência, timeouts maiores                 |
| `Laboratório` | Máxima agressividade para testes controlados                       |
| `Overnight`   | Runs longos sem pressa — conservador, sem limite de entradas       |

Selecione o preset e clique em `Aplicar preset` para sobrescrever os parâmetros atuais.

#### Import/Export de bundle

- `Exportar bundle` — cria um `.zip` com `gui_settings.json` + todos os arquivos de `config/`
- `Importar bundle` — restaura um bundle exportado anteriormente

### Aba Automação

Configura e monitora agendamento sem precisar de terminal.

| Elemento           | Descrição                                         |
| ------------------ | ------------------------------------------------- |
| Tipo de automação  | systemd timer ou crontab                          |
| Comando            | `daily`, `update`, `validate`, etc.               |
| Agendamento        | Expressão systemd calendar ou cron                |
| Preview            | Mostra o conteúdo exato que será gravado          |
| Status real        | Verifica se a automação já está instalada e ativa |
| Instalar / Remover | Botões de ação com confirmação                    |

### Aba Snapshots

| Ação                | Descrição                                                         |
| ------------------- | ----------------------------------------------------------------- |
| `Capturar snapshot` | Salva o estado atual de `data/dashboard/`                         |
| Lista de snapshots  | Mostra todos os snapshots gravados com timestamp e label          |
| `Comparar`          | Abre um comparador visual HTML entre os 2 snapshots mais recentes |

Snapshots ficam em `data/dashboard/snapshots/`.
Comparadores em `data/dashboard/comparisons/`.

### Abas de arquivos editáveis

Edite diretamente pela GUI:

| Aba       | Arquivo                       |
| --------- | ----------------------------- |
| Fontes    | `config/sources.txt`          |
| Seeds     | `config/discovery_seeds.txt`  |
| Allowlist | `config/source_allowlist.txt` |
| Filtros   | `config/filters.txt`          |
| EPGs      | `config/epgs.txt`             |
| Perfis    | `config/profiles.json`        |

Se o arquivo for JSON (`profiles.json`), a GUI valida antes de gravar.

### Aba Perfis (editor)

Editor estruturado para `config/profiles.json`, sem precisar editar JSON manualmente.

| Controle              | Função                                                  |
| --------------------- | ------------------------------------------------------- |
| Novo / Duplicar       | Cria um perfil vazio ou copia o perfil selecionado      |
| Mover para cima/baixo | Reordena a saída de `profiles.json`                     |
| Remover               | Exclui o perfil selecionado                             |
| Formulário            | Edita slug, título, descrição, fontes, filtros e limite |
| Salvar JSON           | Grava `config/profiles.json` validado                   |
| Recarregar            | Descarta alterações não salvas e relê o arquivo         |

---

## Métricas do workspace

O painel superior direito exibe em tempo real:

| Métrica         | Fonte                                     |
| --------------- | ----------------------------------------- |
| Fontes          | `latest.json → metrics.sources_total`     |
| Entradas master | `latest.json → metrics.merged_entries`    |
| Validados       | `latest.json → metrics.validated_entries` |
| Perfis          | `latest.json → metrics.profiles_total`    |

Atualizado automaticamente após cada operação que chama `./iptv dashboard`.

---

## Painel de log

- Exibe saída em tempo real do processo em execução
- Rolagem automática com buffer de texto
- Distingue linhas de log normais, avisos (`warn`) e erros (`bad`)
- Máximo de 40 mensagens processadas por tick (120ms) para manter a GUI responsiva

---

## Control room web

O botão `Start control room` sobe um servidor HTTP em `http://127.0.0.1:8472/`.

- O servidor roda em background — a GUI continua responsiva
- Clique `Open browser` para abrir o dashboard web
- Altere host/porta em Configurações → Control room
- Se mudar host/porta com o servidor já ativo, clique `Stop` e `Start` novamente
- O Control Room expõe `GET /api/status` e `POST /api/update|fetch|merge|normalize|profiles|archive|dashboard` para automação local
- Em telas móveis, o web UI ativa dock inferior com atalhos para `Buscar`, `Player` e `Lista`, respeitando safe-area de smartphones

---

## Playback

O botão `Play URL` abre uma caixa de diálogo para digitar uma URL e escolher o player:

| Player   | Notas                               |
| -------- | ----------------------------------- |
| `mpv`    | Recomendado — inicia em fullscreen  |
| `vlc`    | Alternativa                         |
| `ffplay` | Debug — mostra informações técnicas |

---

## Launcher desktop

O arquivo `iptv-control-room.desktop` permite instalar o app no menu do sistema:

```bash
cp iptv-control-room.desktop ~/.local/share/applications/
mkdir -p ~/.local/share/icons/hicolor/256x256/apps
cp assets/iptv-control-room.png ~/.local/share/icons/hicolor/256x256/apps/iptv-control-room.png
gtk-update-icon-cache ~/.local/share/icons/hicolor 2>/dev/null || true
```

O launcher usa `Icon=iptv-control-room`; por isso o PNG precisa estar instalado no tema de ícones local ou o arquivo `.desktop` precisa ser ajustado para apontar para um caminho absoluto.

---

## Observações práticas

- A GUI dispara os mesmos subprocessos que `./iptv` — o comportamento é idêntico
- Só uma tarefa pesada pode rodar por vez (a GUI exibe aviso se tentar sobrepor)
- O botão `Cancelar` envia SIGTERM para o subprocesso em execução
- Parâmetros salvos em `config/gui_settings.json` — edite manualmente se necessário
- O log não tem limite de linhas mas pode ser limpo a qualquer momento
