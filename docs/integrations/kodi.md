# StreamWorks no Kodi

Há dois caminhos, e eles podem conviver no mesmo Kodi:

| | Addon `plugin.video.streamworks` | Ponte M3U/XMLTV (IPTV Simple) |
| --- | --- | --- |
| Onde aparece | Addons de vídeo | TV, com a grade do Kodi |
| Ao vivo | por categoria, com o programa de agora e o próximo | todos os canais, com guia completo, grupos e troca por número |
| Filmes, séries e busca | sim | não |
| Favoritos do Hub | sim, só leitura | não |
| Fonte que caiu | tenta a próxima do mesmo canal | cada entrada da playlist é uma fonte |
| Acesso | endereço do servidor e token de aparelho | playlist no disco, NAS ou HTTP |

Use a **ponte** para assistir TV com controle remoto: trocar de canal com as
setas, ver a grade e os recursos de PVR do Kodi. Use o **addon** para Cinema,
busca e favoritos, ou quando o Kodi está fora da rede do servidor.

## Addon de vídeo

### Instalar

Requer Kodi 21 (Omega) e um servidor StreamWorks no ar.

1. Gere o pacote no checkout com `python tools/build_kodi_addon.py`. O zip sai
   em `dist/kodi/`, com a soma ao lado
   (`cd dist/kodi && sha256sum -c *.sha256`). A publicação na release ainda não
   existe.
2. No Kodi, ligue *Configurações → Sistema → Addons → Fontes desconhecidas*.
3. Em *Addons → Instalar a partir de um arquivo zip*, escolha
   `plugin.video.streamworks-<versão>.zip`.
4. No Hub, em **Configurações → Aparelhos**, emita um token para este Kodi. O
   padrão (`catalog` e `preferences`) basta. Pela CLI:
   `streamworks cli device-token create --label "Kodi da sala"`.
5. Nas configurações do addon, informe o endereço e o token e use
   **Testar conexão**.

| Onde está o Kodi | Endereço |
| --- | --- |
| Fora da rede, pelo gateway | `https://<host>/catalog` |
| Na rede local, direto no Control Room | `http://<IP>:8472` (IP, não nome) |

Sem `http://` ou `https://`, vale HTTPS. Um endereço sem HTTPS pede confirmação
uma vez, porque o token passa sem proteção pela rede.

O `inputstream.adaptive` é usado para HLS e DASH quando está instalado. Ele
acompanha o Kodi em Windows, macOS e Android; em distribuições Linux costuma
ser um pacote à parte (`kodi-inputstream-adaptive` no Debian e no Ubuntu).

### Atualizar

Instale o zip novo por cima, pelo mesmo menu: endereço e token ficam. Não há
atualização automática, porque ela exige um repositório do Kodi publicado. Para
tirar o acesso, revogue o aparelho no Hub.

### Limites

- Favoritos são só leitura: marque e desmarque no Hub ou no app Android. Item
  salvo de addon (Stremio) não aparece, nem os catálogos de addons e as listas
  do usuário.
- Não há progresso compartilhado com o Hub, legenda externa nem seletor manual
  de fonte. O Kodi guarda o próprio ponto de retomada.
- O guia mostra o programa de agora e o próximo. A grade completa é da ponte.
- Fonte em endereço de rede local é pulada, salvo no próprio servidor. A opção
  **Permitir fontes na rede local** libera.
- DASH com chave (ClearKey) ou DRM não é tratado.
- O addon não registra token nem URL de stream, mas **o Kodi registra a URL da
  fonte** no `kodi.log` quando ela não abre, e sempre com o log de depuração
  ligado. Essa URL pode trazer a credencial da fonte: revise o arquivo antes de
  compartilhá-lo. O token do servidor não aparece nele.
- O token fica em texto puro no perfil do Kodi
  (`userdata/addon_data/plugin.video.streamworks/settings.xml`), como em todo
  addon. Emita um por aparelho.

### Mensagens de erro

| Mensagem | O que fazer |
| --- | --- |
| O servidor recusou o token (401) | emitir outro token no Hub |
| O servidor recusou este endereço (403) | usar o IP do servidor, não o nome |
| Não respondeu como StreamWorks (404) | conferir o `/catalog` no fim do endereço |
| O servidor redireciona | informar o endereço final |
| Conexão segura falhou | conferir o certificado ou começar com `http://` |
| Nenhuma fonte respondeu | todas as fontes do canal ou título falharam |

O desenho e as decisões estão em
[Addon de vídeo do Kodi](../architecture/kodi-addon.md).

## Ponte M3U/XMLTV: IPTV Simple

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
