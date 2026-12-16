# StreamWorks + Kodi IPTV Simple

O StreamWorks configura o Kodi para consumir a playlist validada, por padrão
`playlists/current/functional.m3u` dentro do checkout.

O add-on usado é o `pvr.iptvsimple` / IPTV Simple Client. Ele lê M3U, XMLTV/EPG e logos de canal a partir dos metadados da playlist.

## Versões compatíveis

Os add-ons precisam ser da mesma linha do Kodi instalado: no Kodi 21.x, a linha
Omega. Builds 22.x (branch Piers) num Kodi 21 aparecem como incompatíveis e o
Kodi os desabilita sozinho.

O StreamWorks usa, todos no perfil do usuário (`~/.kodi`):

| O quê | Onde |
| --- | --- |
| `pvr.iptvsimple` compilado | `~/.kodi/addons/pvr.iptvsimple` |
| Entradas de HLS, DASH e RTMP | `~/.kodi/addons/inputstream.ffmpegdirect`, `inputstream.adaptive` e `inputstream.rtmp` |
| Configuração do add-on | `~/.kodi/userdata/addon_data/pvr.iptvsimple/settings.xml` |
| Backups do add-on | `~/.kodi/addon-backups/` |

A configuração aponta para a playlist e para o primeiro guia de
`config/epgs.txt`.

## Comandos do workspace

Rode todos a partir da raiz do checkout.

Diagnosticar Kodi e add-ons:

```bash
streamworks kodi-status
```

Instalar o `pvr.iptvsimple` compilado no perfil local do Kodi:

```bash
streamworks kodi-install-addon
```

Instalar os `inputstream.*` compilados no perfil local do Kodi:

```bash
streamworks kodi-install-inputstreams
```

Pelo Hub (API `/api/kodi/*`), a origem dos addons é sempre
`STREAMWORKS_KODI_BUILD_ROOT` (padrão `~/git-clones/xbmc/addons-omega`) e a
playlist é a padrão. A API recusa `source`, `source_root` e `list_path` com
HTTP 400: ela pode ficar exposta na LAN, e aceitar caminho do cliente a
transformaria num instalador de `.so` arbitrário. Caminhos explícitos continuam
disponíveis só na CLI.

Regravar apenas a configuração M3U/EPG do add-on:

```bash
streamworks kodi-addon
```

Usar uma playlist em NAS/servidor remoto, sem depender do filesystem local do
host que roda o Kodi:

```bash
streamworks kodi-addon --url smb://nas.local/media/iptv/functional.m3u
```

Usar o StreamWorks como origem HTTP da playlist para um Kodi em outra máquina da
rede. O servidor precisa estar acessível pelo IP informado:

```bash
streamworks control-room --host 0.0.0.0 --no-open
streamworks kodi-setup --remote --control-room-url http://192.168.1.10:8472/
```

No modo remoto, o add-on recebe `m3uPathType=1` e `m3uUrl=<URL>`. Esquemas
aceitos: `http`, `https`, `smb`, `nfs` e `upnp`.

Configurar e abrir o Kodi:

```bash
streamworks kodi-setup
```

## Recompilar os add-ons

Os comandos de instalação copiam o que estiver em `STREAMWORKS_KODI_BUILD_ROOT`
(padrão `~/git-clones/xbmc/addons-omega`). Para gerar esse diretório, clone os
add-ons na linha do seu Kodi e compile com o CMake de cada um, apontando a
instalação para lá:

- [`pvr.iptvsimple`](https://github.com/kodi-pvr/pvr.iptvsimple);
- [`inputstream.ffmpegdirect`](https://github.com/xbmc/inputstream.ffmpegdirect),
  [`inputstream.adaptive`](https://github.com/xbmc/inputstream.adaptive) e
  [`inputstream.rtmp`](https://github.com/xbmc/inputstream.rtmp).

```bash
cmake --build <pasta de build do add-on> --parallel "$(nproc)"
```

Depois instale no Kodi com `streamworks kodi-install-addon` ou
`streamworks kodi-install-inputstreams`.

## Ativar TV ao vivo no Kodi

Depois do add-on e das dependências:

```text
Settings -> Add-ons -> My add-ons -> PVR clients -> IPTV Simple Client -> Enable
Settings -> PVR & Live TV -> General -> Clear data
```

Reinicie o Kodi. A tela `TV` / `Live TV` deve aparecer no menu principal.

## Recuperação

Cada execução de `streamworks kodi-install-addon` preserva o add-on anterior
como backup fora da pasta varrida pelo Kodi, em
`~/.kodi/addon-backups/pvr.iptvsimple.backup-AAAAMMDD-HHMMSS`.

Para voltar manualmente:

```bash
rm -rf ~/.kodi/addons/pvr.iptvsimple
mv ~/.kodi/addon-backups/pvr.iptvsimple.backup-AAAAMMDD-HHMMSS ~/.kodi/addons/pvr.iptvsimple
```

## Referências

- Kodi Wiki: <https://kodi.wiki/view/Add-on:PVR_IPTV_Simple_Client>
- Add-on oficial: <https://kodi.tv/addons/omega/pvr.iptvsimple/>
- Fonte do add-on: <https://github.com/kodi-pvr/pvr.iptvsimple>
