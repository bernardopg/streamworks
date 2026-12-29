# StreamWorks Hub

O Hub é o launcher e a aplicação principal. A tela inicial mostra o que a
pessoa estava vendo (continuar assistindo, recentes e favoritos) e uma faixa
com as superfícies TV/Desktop, Web/iOS, Android/TV e Operações/CLI. Todas levam
à mesma identidade e ao mesmo catálogo.

<p align="center">
  <img src="../assets/screenshots/hub-cinema.png" alt="Cinema do Hub: grade de filmes com busca por Aventura e filtros de país e gênero" width="92%" />
</p>

## Abrir

```bash
streamworks                 # produção local
streamworks desktop --dev   # hot reload
streamworks desktop --rebuild
```

Na primeira execução, o launcher usa `bun install`, compila o renderer e abre o
Electron. O aplicativo mantém instância única, inicia o backend, registra tray,
notifica quando os serviços ficam prontos e encerra processos filhos ao sair.

## Áreas internas

Para conferir qual versão está aberta, entre em **Administração**. O número
ao lado do título identifica a interface carregada no dispositivo.

Em **Perfil**, escolha a tela inicial, reorganize atalhos e defina os quatro
botões que acompanham o Menu no celular. A Biblioteca reúne Favoritos,
Retomar, Minha lista e Histórico.

Em **Playlists**, confira o indicador **Em uso**. A lista geral vem ativa.
Ao ligar uma lista específica, ela substitui a geral. Ligue outras para
combinar suas fontes. Por exemplo, combine uma seleção brasileira com uma
de esportes dos EUA quando houver canais compatíveis. A disponibilidade de cada
transmissão depende das fontes. Ao reativar a geral, as seleções individuais
saem de uso. Desligar todas deixa o Ao vivo vazio.

A escolha fica neste navegador ou instalação do Hub. Não altera o catálogo
publicado, os arquivos para download, o pipeline nem o Cinema.

- **Explorar** reúne guia, esportes, rádio, infantil e categorias de TV.
- **Ao vivo** (`#/live/*`): destaques, categorias, países, marcas, busca e player de canais lineares.
- **Cinema** (`#/cinema`): filmes, séries, temporadas, episódios, países e gêneros vindos do snapshot VOD independente, com pôster, backdrop e ficha técnica do TMDB quando `vod-enrich` já rodou. Cada filme aparece uma vez, com todas as fontes dentro: "Assistir" toca a melhor e passa para a próxima quando uma falha, e "Escolher a fonte" na ficha deixa começar por outra.
- **Addons**: em Configurações → Addons instala-se um addon por URL (protocolo do Stremio); as fileiras e a busca dele aparecem no Cinema, em "Dos seus addons", e a ficha lista os streams por addon. "Enviar para a TV" manda um addon à TV pelo código que ela mostra. Guia em [Addons](../integrations/addons.md).
- **Seções do Cinema**: Animes, Doramas, Novelas, Novelinhas e Desenhos, na barra de filtros. A seção escolhida filtra as fileiras dos addons e o catálogo próprio. Regras em [Addons](../integrations/addons.md#seções-do-cinema).
- **Buscar** separa canais e rádios do Cinema. Nos resultados dos addons, confira a origem antes de abrir a ficha.
- **Operações**: visão geral (VPN, cron, integrações, últimos runs e fila),
  validação com card por preset e benchmark, pipeline, estatísticas, insights,
  histórico, Kodi, diagnóstico e configuração. Estatísticas é uma aba de
  Operações; `#/operations/stats` abre direto nela.

## Player

- Um clique no card toca a melhor fonte; "Fontes" no card e a gaveta do player
  trocam de fonte. O probe da origem fica em cache por 3 min e é antecipado
  quando o card recebe hover ou foco.
- `PageUp`/`PageDown` (ou `ChannelUp`/`ChannelDown` de controle remoto) trocam
  de canal na ordem da tela que abriu o player; `Backspace` volta ao último.
- Minimizar deixa o player num canto e devolve o teclado à biblioteca;
  Picture-in-Picture usa o suporte nativo do Chromium/Safari.
- Filmes e episódios retomam da posição salva (a partir de 30 s e até 95%).

<p align="center">
  <img src="../assets/screenshots/hub-player.png" alt="Player do Hub tocando um filme sob demanda com barra de progresso e controles" width="92%" />
</p>

### Quando a primeira fonte falha

Abra o painel do canal e procure a marca **Atual** em **Fontes & qualidade**.
Neste exemplo, o Hub verifica a fonte Principal do canal Prisma Lunar. Ela
responde com erro 404 e o Hub passa automaticamente para a Reserva. A marca
muda de linha e a resolução aparece quando o vídeo começa a tocar.

<p align="center">
  <img src="../assets/screenshots/hub-fonte-principal.png" alt="Antes da troca, o Hub verifica a fonte Principal do canal Prisma Lunar" width="48%" />
  <img src="../assets/screenshots/hub-fallback.png" alt="Depois da troca automática, o vídeo toca pela fonte Reserva em 720p" width="48%" />
</p>

## Dados pessoais e guia

No **Guia**, compare os horários de **Agora** e **A seguir** por categoria.
Selecione a linha do canal para abrir o player.

<p align="center">
  <img src="../assets/screenshots/hub-guia.png" alt="Guia com a programação atual e a próxima de TV aberta, notícias e documentários" width="92%" />
</p>

Favoritos, recentes e progresso de VOD ficam no `localStorage` e, com o
backend pronto, em `data/hub-preferences.json` via `GET`/`POST
/api/preferences` (mesmo token de controle das mutações; última escrita vence
pelo `updated_at`). O progresso é a exceção: ele é mesclado
[por título](../architecture/library-sync.md), sem a URL do stream. Favoritos guardam a chave do grupo; os antigos, por id de
variante, são resolvidos por `GET /api/channel-groups/lookup?keys=` e migrados.

`GET /api/guide?ids=` devolve o programa atual e o próximo por `tvg-id`. O
índice é montado sob demanda a partir de `config/epgs.txt` (e
`epgs.local.txt`), guarda só os canais do catálogo numa janela de 2 h para trás
e 18 h para frente, e é refeito a cada 6 h; enquanto indexa, a resposta traz
`ready: false`. Os guias são baixados quatro por vez e lidos em série, na ordem
do arquivo, que é a preferência: o primeiro guia que cobre um canal vence. Se
todos falharem, a nova tentativa vem em 15 min.

`GET /api/guide/now` alimenta a página "Ao vivo": para cada categoria com
programa no ar, os canais funcionando (um item por canal, com `now` e `next`)
e, em esportes, os próximos programas das 12 h seguintes em ordem de horário.
Transmissão com cara de evento ("A x B", "ao vivo") vem antes. A resposta
leva até 12 canais por categoria (24 em esportes), 16 próximos e quatro
fontes por canal. Essa rota lê o índice de canais e o guia locais; sem o
índice, devolve `sections: []` e a página aponta para a grade.

No Hub desktop, o backend embutido só tem a playlist de canais. Com a playlist
remota configurada (`.../p/<token>/playlists/functional.m3u`), ele busca o
Cinema e o guia no mesmo servidor, em `.../p/<token>/api/vod/*` e
`.../p/<token>/api/guide`. O guia do servidor fica em cache por 1 min por lista
de ids. Qualquer falha cai no que há localmente: Cinema "indisponível" e o
guia montado com os XMLTV do pacote. O catálogo em tela é conferido a cada
minuto (a cada 4 s enquanto está vazio), então a primeira sincronização e o
catálogo novo de cada dia aparecem sem reabrir o app.

Onde há uma máquina de cálculo separada, ela monta o índice
(`python src/hub_guide.py build`) e publica `data/guide/index.json.gz`; o
control-room adota o arquivo enquanto ele tiver menos de 12 h e não baixa
nada. Detalhes em `docs/operations/docker-local.md`.

O `tvg-id` do catálogo raramente é idêntico ao id do guia (`tyc sports.ar`
contra `TyCSports.ar`). Sem id idêntico, o canal casa pela chave normalizada
(`hub_guide.guide_key`: sem acento, caixa, pontuação e marca de qualidade) do
id ou de um `display-name` do guia. O sufixo de país fica na chave, então
`canal5.mx` não casa com `canal5.sv`. A resposta volta sempre na chave que o
cliente enviou.

Quando nenhum guia conhece o `tvg-id`, vale o nome do canal (`tvg-name`) com o
país (`tvg-country`), contra o sufixo de país do id do guia (`globorj.br`). O
casamento é exato, só entra na montagem da máquina de cálculo e vira um apelido
no índice: o id do canal não muda. Canal sem país, canal numerado e id usado
por canais que levam a guias diferentes ficam sem guia.

`GET /api/channel-groups?compact=1` omite `primary` quando ela é a primeira
variante, os logos candidatos das variantes secundárias e a ficha de auditoria
do catálogo; o Hub sempre pede o formato compacto.

## Desktop Linux

```bash
streamworks install
```

O instalador cria `~/.local/bin/streamworks`, instala um único `.desktop`,
copia todos os tamanhos hicolor, atualiza caches XDG e remove launchers antigos.
O `.desktop` usa `Icon=streamworks` e `StartupWMClass=streamworks`.

## Atualizar o Hub no Linux

Em **Configurações → Desktop**, você pode desligar a consulta diária. O Hub
empacotado consulta a última release estável no GitHub 30 segundos após abrir
e a cada 24 horas, sem enviar identificador pessoal. Reutiliza o ETag durante
a sessão e deixa falhas de rede para a próxima consulta. O aviso de versão
nova não inicia download.

Para pacotes do sistema, use o gerenciador que fez a instalação (por exemplo,
`yay -S streamworks-bin` no AUR) ou a página da versão indicada no Hub.
O Hub só oferece **Baixar e instalar** para um AppImage x86_64 dentro da
pasta pessoal, sem links, com arquivo e diretório graváveis pelo dono e sem
escrita para terceiros. Também precisa de `gpg` e `gpgv` em `/usr/bin`.
O sistema de arquivos precisa aceitar links físicos para guardar a cópia.

Ao confirmar, o Hub verifica a assinatura de `SHA256SUMS` com a chave pública
incluída no aplicativo e confere o tamanho e o SHA-256 do AppImage da versão
escolhida. O manifesto assinado vincula o nome do pacote ao conteúdo. Usar
esse mesmo caminho do instalador dispensa outro feed e a dependência
`electron-updater`, cujo hash no feed não verifica essa assinatura GPG.

O Hub preserva as permissões e troca o arquivo pelo mesmo caminho com
`rename`. Encerre o Hub, inclusive na bandeja, e abra novamente. O nome do
arquivo pode continuar indicando a versão antiga. Para voltar, feche o Hub
e restaure a cópia ao lado do executável antes da próxima atualização.
Ajuste o caminho abaixo para o arquivo que você usa.

```bash
app="$HOME/.local/bin/streamworks-hub"
mv -- "$app.previous" "$app"
```

## Empacotar

```bash
cd apps/hub
npm run package:linux
```

O AppImage inclui o backend Python, configuração inicial, renderer e assets.
O Flatpak tem build próprio, fora da release: veja [Hub em Flatpak](flatpak.md).
Só há pacotes para Linux: o `package.json` não declara targets de Windows ou
macOS, e o runtime Python embarcado (`tools/prepare_python_runtime.sh`) é o
de Linux x86_64. O custo de atender os outros dois está em
[Hub para Windows e macOS](../architecture/hub-windows-macos.md).

Antes do empacotamento, `tools/prepare_electron_icons.sh` monta
`apps/hub/build/icons/NxN.png` a partir de `assets/icons/hicolor`. O
electron-builder deriva os diretórios de ícone do que encontra em
`build.icon`: um PNG único produz um diretório com as dimensões daquele
arquivo, e um tamanho fora do `index.theme` do hicolor é ignorado pelo lookup,
deixando o lançador com o ícone genérico. A lista de tamanhos é única, em
`tools/icon_sizes.sh`, e vale para os pacotes nativos, o AppImage, o pacote AUR
e o `streamworks install`; `tests/test_brand_assets.py` falha se algum
consumidor divergir dela. Para regerar os bitmaps a partir do master, use
`tools/generate_brand_assets.sh`.

Para validar exatamente o artefato produzido, execute em uma sessão gráfica:

```bash
sh tools/smoke_linux_package.sh \
  apps/hub/dist/StreamWorks-Hub-<versão>-x86_64.AppImage
```

O smoke só passa quando o Python portátil inicia o backend e `/api/state`
responde corretamente; assim, dependências ausentes no pacote não ficam
mascaradas pelos testes Electron com backend controlado.

## Segurança e testes de boot

O renderer Electron usa `contextIsolation`, sandbox e `webSecurity`, sem
`nodeIntegration`. O preload expõe somente a bridge documentada; IPCs rejeitam
origens fora do renderer empacotado, da PWA local e do servidor de
desenvolvimento explicitamente configurado. Navegações inesperadas e permissões
do Chromium são bloqueadas por padrão, e a CSP de produção não contém
`unsafe-eval` nem scripts inline.

Depois de compilar, valide Web e Electron em Linux headless com:

```bash
cd apps/hub
npm run build
npm run test:e2e
```

O smoke Electron reutiliza um perfil temporário entre dois starts e verifica a
URL final, sandbox, preload, token de controle, IPCs e bloqueio de navegação.

## Roadmap do Hub

Derivado da auditoria de 2026-11-01 (Hub `v1.13.0`). As tarefas detalhadas,
com critérios de aceite, ficam no `TODO.md` local (IDs `HUB-P*`, `HUB-F*` e
`HUB-U*`); aqui fica o que é durável.

Linha de base medida na PWA local: LCP 187 ms e CLS 0,01, mas logos levavam
até 8,2 s pelo proxy, o player esperava ~3 s de probe antes de carregar, o boot
baixava ~3,6 MB de grupos e o `index.js` saía sem minificar (1,07 MB).

1. **Desempenho:** allowlist de logos em O(1); probe em cache e antecipado;
   boot que carrega só a categoria aberta; payload compacto de grupos; sem
   redesenho global a cada poll; assets minificados, com gzip e cache
   imutável.
2. **Funcionalidade:** zapping e último canal no player; guia "agora / a
   seguir"; mini-player e Picture-in-Picture; um clique toca a melhor fonte;
   favoritos por grupo, persistidos no backend; janela que lembra tamanho e
   posição; país preferido primeiro; continuar assistindo no Cinema.
3. **UI:** início com conteúdo em vez de vitrine de plataformas; Cinema mais
   direto; player sem jargão técnico; menos buscas e rótulos repetidos;
   filtros e ícones consistentes; logos sem sobrepor selos; contraste 4,5:1.

Fora do escopo desta rodada: keep-alive HTTP/1.1 no control-room (exige
revisar todas as respostas em streaming) e o consumo de `/api/preferences`
pelo app Android.

Status em 2026-11-01: todos os itens de desempenho, funcionalidade e UI acima
foram implementados; seguem pendentes apenas os dois itens fora de escopo.
