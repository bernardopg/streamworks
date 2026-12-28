# Addon de vídeo do Kodi (ADD-13)

`integrations/kodi/plugin.video.streamworks/` é um cliente do Control Room que
roda dentro do Kodi 21 (Omega). Ele não substitui a ponte M3U/XMLTV. Uso,
limites e a escolha entre os dois estão em
[Kodi](../integrations/kodi.md).

## Módulos

| Arquivo (`resources/lib/`) | Papel | Importa `xbmc*` |
| --- | --- | --- |
| `client.py` | HTTP, token, prazos, tetos e cache por ETag | não |
| `models.py` | reduz o JSON da API ao que as listas mostram; extrai as fontes | não |
| `playback.py` | confere a URL, monta cabeçalhos, sonda e escolhe a fonte | não |
| `app.py` | rotas: o que cada pasta lista e cada item toca | não |
| `kodi.py` | listas, diálogos, configurações e player | sim |

Só `kodi.py` conhece o Kodi. Os testes trocam os módulos `xbmc*` por stubs
(`tests/support/kodi_stubs.py`) e falam por HTTP com um servidor sintético
(`tests/support/kodi_server.py`), que responde com os exemplos de
`tests/fixtures/contracts/`. O addon usa só a biblioteca padrão: não há como
importar `src/addon_fetch.py` dentro do Kodi, então os limites dele (tamanho,
prazo total, redirecionamento, rede privada) foram refeitos aqui.

## Rotas da API

Todas já existiam e passam pelo gateway com o token de aparelho. Nada mudou no
servidor.

| Tela | Rota | Escopo do token |
| --- | --- | --- |
| Categorias e canais | `/api/categories`, `/api/channel-groups` | `catalog` |
| Programa de agora | `/api/guide?ids=` | `catalog` |
| Cinema | `/api/vod/summary`, `movies`, `series`, `series/<id>/episodes` | `catalog` |
| Fontes na hora de tocar | `/api/channel-groups/lookup`, `/api/vod/sources` | `catalog` |
| Favoritos | `/api/preferences` (só leitura) | `preferences` |

`/api/guide/now` ficou de fora porque o gateway não a publica, e o catálogo v3
porque obrigaria a baixar o catálogo inteiro para mostrar uma pasta.

## Decisões

- **URL de lista sem segredo.** O Kodi grava as URLs `plugin://` no log e no
  banco dele. Elas levam só ação, chave e página. A fonte é pedida de novo ao
  servidor na hora de tocar, o que também evita URL vencida.
- **Cache só do que a lista mostra.** O corpo de `/api/channel-groups` traz URL
  de stream com credencial. `Client.get` grava o resultado de `models`, sem URL
  nem cabeçalho, em arquivos `0600` (64 no máximo). Cada uso revalida o ETag;
  sem servidor não há lista velha, porque as fontes dela já não valeriam. As
  rotas de VOD e do guia não mandam ETag e não entram no cache.
- **Redirecionamento da API é erro.** Seguir levaria o token a outro host. O
  proxy do ambiente também é ignorado.
- **HTTP só com confirmação**, gravada para aquele endereço. Trocar o endereço
  pergunta de novo. Antes da resposta, nenhum pedido sai.
- **A fonte não escolhe opções do player.** No Kodi, o que vem depois de `|`
  na URL são opções do cURL, inclusive desligar a conferência do certificado.
  O `|` da fonte é codificado; os cabeçalhos passam pela mesma lista de
  `src/iptv_playback_headers.py`. Só `http(s)`, `rtmp(s)` e `rtsp` chegam ao
  player: `plugin://` e `file://` executariam ou leriam algo local.
- **Fonte em rede privada é pulada**, salvo no próprio servidor ou com a opção
  ligada. A conferência é do addon; o player resolve o nome de novo e segue os
  próprios redirecionamentos, então ela reduz o risco e não o elimina.
- **`inputstream.adaptive` opcional.** Exigi-lo impediria instalar o zip onde a
  distribuição o entrega em pacote à parte. Sem ele, HLS toca pelo player
  nativo; DASH pode não abrir.

## Troca de fonte

1. Com duas fontes ou mais, o addon pede cada uma com os cabeçalhos dela
   (6 s por fonte, 8 fontes, 40 s no total) e pula a que dá erro. Com uma só,
   vai direto ao player: muitos provedores permitem uma única conexão.
2. A primeira que responde vai para `setResolvedUrl`. O script continua vivo
   até a primeira imagem, por até 45 s.
3. Se o player não abre, a próxima fonte entra por `xbmc.Player().play`,
   porque `setResolvedUrl` só vale uma vez por pedido.

Comportamento medido no Kodi 21.2, que os stubs repetem:

- fonte que não abre gera `onPlayBackStarted` e `onPlayBackStopped`, **não**
  `onPlayBackError`, e em seguida a caixa modal "Playback failed";
- desistir gera no máximo `onPlayBackStopped`, sem a caixa. É a caixa que
  separa os dois casos, e o addon a fecha antes de tentar a próxima fonte;
- cancelar enquanto abre pode não gerar aviso nenhum. Um segundo
  `onPlayBackStarted` indica que outro vídeo assumiu, e a espera acaba.

## Pacote

`tools/build_kodi_addon.py` gera em `dist/kodi/` o zip, `addons.xml` e um
`.sha256` de cada. Ordem, data e modo são fixos e não há compressão, porque a
saída do deflate muda com a versão da zlib. Arquivo de tipo inesperado na pasta
interrompe o empacotamento.

A versão do addon fica no `addon.xml` e é independente da versão do projeto:
o Kodi só oferece a atualização quando ela sobe.

As imagens saem da marca do repositório:

```bash
cd integrations/kodi/plugin.video.streamworks/resources/media
rsvg-convert -w 512 -h 512 ../../../../../assets/brand/streamworks-icon-bleed.svg -o /tmp/icon.png
convert /tmp/icon.png -background '#07070D' -alpha remove -alpha off -strip icon.png
rsvg-convert -w 620 ../../../../../assets/brand/streamworks-logo-dark.svg -o /tmp/logo.png
convert -size 1920x1080 radial-gradient:'#1B1440'-'#07070D' /tmp/logo.png \
  -gravity center -composite -strip -quality 88 fanart.jpg
```

## Verificar

```bash
pytest tests/test_kodi_addon.py tests/test_build_kodi_addon.py -q -W error
ruff check integrations/kodi && ruff format --check integrations/kodi
python tools/build_kodi_addon.py
uvx kodi-addon-checker --branch omega integrations/kodi/plugin.video.streamworks
```

O `kodi-addon-checker` baixa a lista de addons de `mirrors.kodi.tv`; sem acesso
a esse host ele fica repetindo a tentativa. É ferramenta de desenvolvimento e
não entra em nenhum `requirements`.
