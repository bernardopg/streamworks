# StreamWorks + Kodi IPTV Simple

Este projeto centraliza a configuração do Kodi para consumir a playlist validada em:

```text
/home/bitter/development/streamworks/playlists/current/functional.m3u
```

O add-on usado é o `pvr.iptvsimple` / IPTV Simple Client. Ele lê M3U, XMLTV/EPG e logos de canal a partir dos metadados da playlist.

## Estado atual desta máquina

Em 2026-04-26, o Kodi local está na versão 21.3. Os add-ons precisam ser da
linha Omega/21.x. Builds 22.x da branch Piers foram removidos do caminho ativo
porque o Kodi 21.3 os marca como incompatíveis e desabilita automaticamente.

O `pvr.iptvsimple` Omega compilado foi instalado em:

```text
/home/bitter/.kodi/addons/pvr.iptvsimple
```

Os add-ons de entrada Omega também foram compilados e instalados em:

```text
/home/bitter/.kodi/addons/inputstream.ffmpegdirect
/home/bitter/.kodi/addons/inputstream.adaptive
/home/bitter/.kodi/addons/inputstream.rtmp
```

A configuração do add-on foi escrita em:

```text
/home/bitter/.kodi/userdata/addon_data/pvr.iptvsimple/settings.xml
```

Ela aponta para:

```text
M3U: /home/bitter/development/streamworks/playlists/current/functional.m3u
EPG: https://iptv-epg.org/files/epg-br.xml.gz
```

Smoke test local em 2026-04-26:

```text
IPTV Simple Client 21.11.0 carregado
inputstream.adaptive 21.5.18 carregado
inputstream.ffmpegdirect 21.3.8 carregado
inputstream.rtmp 21.1.2 carregado
Playlist: 5547 canais e 72 grupos carregados
EPG: 9 canais carregados
```

## Comandos do workspace

Diagnosticar Kodi e add-ons:

```bash
cd /home/bitter/development/streamworks
streamworks kodi-status
```

Instalar o `pvr.iptvsimple` compilado no perfil local do Kodi:

```bash
cd /home/bitter/development/streamworks
streamworks kodi-install-addon
```

Instalar os `inputstream.*` compilados no perfil local do Kodi:

```bash
cd /home/bitter/development/streamworks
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
cd /home/bitter/development/streamworks
streamworks kodi-addon
```

Usar uma playlist em NAS/servidor remoto, sem depender do filesystem local do
host que roda o Kodi:

```bash
cd /home/bitter/development/streamworks
streamworks kodi-addon --url smb://nas.local/media/iptv/functional.m3u
```

Usar o StreamWorks como origem HTTP da playlist para um Kodi em outra máquina da
rede. O servidor precisa estar acessível pelo IP informado:

```bash
cd /home/bitter/development/streamworks
streamworks control-room --host 0.0.0.0 --no-open
streamworks kodi-setup --remote --control-room-url http://192.168.1.10:8472/
```

No modo remoto, o add-on recebe `m3uPathType=1` e `m3uUrl=<URL>`. Esquemas
aceitos: `http`, `https`, `smb`, `nfs` e `upnp`.

Configurar e abrir o Kodi:

```bash
cd /home/bitter/development/streamworks
streamworks kodi-setup
```

## Recompilar o add-on clonado

O clone fonte está em:

```text
/home/bitter/git-clones/pvr.iptvsimple
```

O build atual instala o resultado compilado em:

```text
/home/bitter/git-clones/xbmc/addons-omega/pvr.iptvsimple
```

Para recompilar:

```bash
cmake --build /home/bitter/git-clones/pvr.iptvsimple/build-omega --parallel "$(nproc)"
```

Depois copie para o Kodi com:

```bash
cd /home/bitter/development/streamworks
streamworks kodi-install-addon
```

## Recompilar inputstreams

Os clones fonte usados para HLS/DASH/RTMP estão em:

```text
/home/bitter/git-clones/inputstream.ffmpegdirect
/home/bitter/git-clones/inputstream.adaptive
/home/bitter/git-clones/inputstream.rtmp
```

O build atual instala o resultado compilado em:

```text
/home/bitter/git-clones/xbmc/addons-omega/inputstream.ffmpegdirect
/home/bitter/git-clones/xbmc/addons-omega/inputstream.adaptive
/home/bitter/git-clones/xbmc/addons-omega/inputstream.rtmp
```

Para recompilar:

```bash
cmake --build /home/bitter/git-clones/inputstreams-build-omega --parallel "$(nproc)"
```

Depois instale no Kodi com:

```bash
cd /home/bitter/development/streamworks
streamworks kodi-install-inputstreams
```

## Ativar TV ao vivo no Kodi

Depois do add-on e das dependências:

```text
Settings -> Add-ons -> My add-ons -> PVR clients -> IPTV Simple Client -> Enable
Settings -> PVR & Live TV -> General -> Clear data
```

Reinicie o Kodi. A tela `TV` / `Live TV` deve aparecer no menu principal.

## Recuperação

Cada execução de `streamworks kodi-install-addon` preserva o add-on anterior como backup
fora da pasta varrida pelo Kodi:

```text
/home/bitter/.kodi/addon-backups/pvr.iptvsimple.backup-YYYYMMDD-HHMMSS
```

Para voltar manualmente:

```bash
rm -rf ~/.kodi/addons/pvr.iptvsimple
mv ~/.kodi/addon-backups/pvr.iptvsimple.backup-YYYYMMDD-HHMMSS ~/.kodi/addons/pvr.iptvsimple
```

## Referências

- Kodi Wiki: <https://kodi.wiki/view/Add-on:PVR_IPTV_Simple_Client>
- Add-on oficial: <https://kodi.tv/addons/omega/pvr.iptvsimple/>
- Fonte usada no clone: <https://github.com/kodi-pvr/pvr.iptvsimple>
