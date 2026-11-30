# Plano: PWA no iPhone/iPad (Safari via Tailscale)

Status: F1 e F2 implementados em 2026-09-22 e commitados em 2026-09-23, com o
backend reconstruído. Falta a verificação manual no iPhone. F3 e F4 abertos. Tarefas espelhadas em `TODO.md` como IOS1–IOS4.

Contexto: acesso por `https://archlinux.<tailnet>.ts.net` (gateway Caddy
`127.0.0.1:8080` → `streamworks-control-room-1:8472`), Safari no iPhone XS
(375×812 pt, notch). A mesma UI React serve Electron e PWA, então toda mudança
visual precisa preservar o desktop (breakpoints `ipadLandscape` 1024 e
`desktop` 1180 em `apps/hub/tailwind.config.ts`).

Ordem sugerida: F2 (VOD) → F1 (notch) → F3 (live) → F4 (escala). F2 e F1 são
correções pequenas com causa já confirmada; F3 precisa de diagnóstico no
aparelho antes do código; F4 é o maior volume de trabalho.

---

## F1 — Notch e relógio sobrepõem a topbar

> Implementado em 2026-09-22. Variáveis `--safe-top/right/bottom/left` em
> `index.css` (valem 0 fora do iOS) e utilitários `pt-safe`, `pb-safe`,
> `pr-safe`, `px-safe`. Topbar com `h-[calc(3rem+var(--safe-top))]`, raiz do
> `App` com `px-safe`, drawers do `CinemaPanel`, `SearchOverlay` e player com
> insets. O `<aside>` lateral do player é absoluto e ignora o padding do pai,
> por isso usa `top/left/bottom` com as variáveis. O `Sidebar` não precisou de
> `pt-safe`: ele fica abaixo da topbar, que já reserva o notch. Falta a
> verificação manual no iPhone.

### Causa (confirmada no código)

`apps/hub/src/renderer/index.html` usa `viewport-fit=cover` e
`apple-mobile-web-app-status-bar-style=black-translucent`. Com isso o conteúdo
desenha por baixo da status bar, e é responsabilidade da página reservar
`env(safe-area-inset-*)`. Só três superfícies fazem isso:

- `SearchOverlay.tsx:179` (top + bottom)
- `VideoPlayer.tsx:895` (top + bottom)
- `Sidebar.tsx:86` (só bottom)

Faltam:

| Superfície | Arquivo | Sintoma no print |
| --- | --- | --- |
| Topbar | `TitleBar.tsx:25` (`h-12`, sem inset) | botão de menu sob o relógio 21:13 |
| Sidebar | `Sidebar.tsx:86` (sem `pt`) | primeiro item sob o notch |
| Drawer de detalhe VOD/série | `CinemaPanel.tsx:376` e `:426` | chip "FALHA" e botão X sob o relógio 21:19 |
| Player em landscape | `VideoPlayer.tsx:895` (sem `pl`/`pr`) | menu e X encostados no notch lateral |
| Landing do Hub | `HubPanel.tsx` | ok em portrait, mas conteúdo sob o notch em landscape |

### Ações

1. Criar utilitários em `index.css` (uma vez, reaproveitados):
   `.pt-safe`, `.pb-safe`, `.px-safe` com `env(safe-area-inset-*)`. Tailwind já
   aceita `pt-[env(...)]`, mas repetir a expressão em 8 lugares é o que gerou
   as lacunas atuais.
2. `TitleBar`: trocar `h-12` fixo por `min-h-12` + `pt-safe`, e `px-3` por
   `max(0.75rem, env(safe-area-inset-left/right))`. No Electron o inset é 0,
   então o desktop não muda.
3. `Sidebar`: adicionar `pt-safe` (drawer em telas estreitas cobre a topbar).
4. `CinemaPanel` (2 drawers): `pt-safe pb-safe` no `<aside>`; o botão fechar
   absoluto precisa de `top: calc(env(safe-area-inset-top) + 1rem)`.
5. `VideoPlayer`: incluir `px-safe` no container fixo (landscape).
6. Avaliar trocar `black-translucent` por `black`: resolve o notch de graça
   quando o app roda instalado na tela inicial, mas perde o visual full-bleed.
   Recomendação: manter `black-translucent` e corrigir os insets (itens 1–5).

### Verificação

- Teste de unidade simples em `TitleBar.test.tsx`/`CinemaPanel.test.tsx`
  checando a classe de safe-area (evita regressão silenciosa).
- Manual no iPhone: portrait, landscape esquerda/direita, Safari e PWA
  instalada ("Adicionar à Tela de Início").

---

## F2 — Nenhum VOD toca ("url fora do catalogo local")

> Implementado em 2026-09-22 (ações 1–4). `VodCatalog.has_url` consulta a
> geração publicada; `HlsRelay.catalog_lookup` recebe essa função em `main()` e
> memoriza o acerto em `dynamic_urls`, então os `Range` seguintes não voltam
> ao SQLite. O índice `idx_items_url` entra no próximo build do VOD; até lá a
> consulta faz varredura (~50 ms, só no primeiro pedido de cada URL). Os 403
> agora trazem `errorCode: "not_in_catalog"`, e o player mostra "não está no
> catálogo publicado". Ações 5–6 só depois de testar no iPhone com o backend
> reconstruído.
>
> Segundo defeito, visto no primeiro teste no iPhone: com a allowlist liberada
> o VOD ainda falhava ("Não consegui estabilizar este Vídeo progressivo"). Os
> arquivos são H.264 High + AAC, que o Safari decodifica. A origem (painel
> Xtream) responde `Range: bytes=0-1` com `Content-Length: 2` e
> `Content-Range: bytes 0-<fim do arquivo>/<total>`. O AVFoundation valida essa
> coerência e aborta; Chrome e mpv ignoram. O `/hls-proxy` agora recalcula o
> fim do `Content-Range` a partir do `Content-Length`
> (`_consistent_content_range`).
>
> Terceiro defeito: com o `Content-Range` corrigido, o Safari abre 5–10
> `Range` em paralelo por filme, e cada um refaz dois 302 até a CDN
> (~1,3–3,6 s). O `tryNative` desiste em 10 s, e a rajada levou o Cloudflare
> da CDN a bloquear o IP do host (403 "Attention Required"). A correção troca
> o caminho: no navegador, o progressivo vai a `/stream-transcode?vod=1`. O
> ffmpeg lê o arquivo por uma conexão sequencial e grava HLS EVENT completo
> (`-hls_list_size 0`, sem apagar segmentos, `#EXT-X-START:TIME-OFFSET=0`).
> A sessão vive 30 min sem acesso (`IPTV_TRANSCODE_VOD_TTL`), e um VOD novo
> encerra o anterior para a conta Xtream manter uma conexão só. O Electron
> segue no `/hls-proxy` com `Range`.

### Causa (confirmada no código e no container)

`HlsRelay` (`src/control_room_server.py:2160`) monta a allowlist anti-SSRF
somente a partir de `_active_playlist_path()`, isto é, `functional.m3u` dos
canais live. As URLs de filmes/episódios vivem em `playlists/current/vod.db`
(17.603 filmes + 267.575 episódios no container) e nunca entram na allowlist.
Resultado: `/api/probe` e `/hls-proxy` respondem 403 `url fora do catalogo
local` (linhas 3112 e 3532) para todo VOD. No Electron isso não aparece porque
o protocolo `iptv://` do main process não consulta essa allowlist.

A mensagem na UI ("Falha de rede ao validar a origem") também está errada: é
uma recusa de política, não falha de rede.

### Ações

1. Em `VodCatalog` (`src/iptv_vod_catalog.py`), adicionar
   `has_url(url) -> bool` com `SELECT 1 FROM items WHERE url = ? LIMIT 1`.
2. Criar índice `CREATE INDEX idx_items_url ON items(url)` no builder
   (`src/iptv_vod.py:312`). Sem ele, cada checagem varre 285 mil linhas; o
   próximo daily já publica o `vod.db` com índice.
3. `HlsRelay.is_allowed`: se a URL não estiver no set live nem em
   `dynamic_urls`, consultar o `VodCatalog` (injetar a instância `vod_store`
   criada em `control_room_server.py:3961`). Não carregar 285 mil URLs em
   memória: a consulta indexada é suficiente.
4. Frontend: mapear 403 do probe para "URL fora do catálogo publicado" em vez
   de "Falha de rede".
5. Verificar o caminho progressivo no Safari depois do desbloqueio:
   `/hls-proxy` já repassa `Range`/`Content-Range`/`Accept-Ranges`
   (linhas 2967–3069), que é o que o `<video>` do iOS exige para MP4. Se a
   origem não suportar `Range`, o iOS recusa; nesse caso cair no
   `/stream-transcode` (já existe) como fallback em `tryNative`.
6. Formatos de VOD que o Safari não decodifica (MKV, AVI, HEVC sem `hvc1`)
   devem ir direto para `/stream-transcode`, igual ao live.

### Verificação

- Testes pytest: `is_allowed` aceita URL do `vod.db`, recusa URL externa;
  `has_url` com e sem índice. Cobre os dois branches (gate de 93%).
- Manual: "O Poderoso Chefão" (`br-ramys-03`) no iPhone.

---

## F3 — Live mostra o primeiro frame e fica preto

> Implementado em 2026-11-01: HLS nativo primeiro no iPhone/iPad, autoplay
> bloqueado vira reprodução muda com "Ativar som", segunda espera no cold
> start do `/stream-transcode`, cache de 10 min dos ffprobe por URL e 502
> quando um live esgota os reinícios do ffmpeg (antes a playlist parada
> deixava a tela preta). O stderr já ia para o log em `_capture_transcode_errors`.
> Falta a verificação manual no iPhone.

### Atualização de 2026-09-22 (relato do usuário)

O stream **toca** depois de recarregar o player ou trocar para uma fonte
alternativa. O defeito é a **primeira carga**, não o decode. Isso rebaixa as
hipóteses 2 e 3 abaixo e aponta para o *cold start* da sessão de transcode:

- antes de subir o ffmpeg, `/stream-transcode` roda `_probe_codecs` e
  `_video_bitstream_is_damaged` (dois `ffprobe` contra a origem);
- depois espera até 20 s pelo primeiro `#EXTINF`;
- o `tryNative` do player desiste em 25 s. Somando probe, conexão à origem e
  primeiro segmento, a primeira tentativa estoura o prazo ou o `play()` chega
  tarde demais (fora do gesto, hipótese 1);
- ao recarregar, a sessão já existe e tem segmentos, então o manifesto volta
  na hora.

Correções candidatas, da mais barata para a mais cara:

1. Na primeira carga, se o prazo estourar e a sessão ainda estiver viva,
   repetir `tryNative` uma vez com a mesma URL (é o que o usuário faz à mão).
2. Pular os probes quando a URL já foi sondada nesta execução (cache por URL).
3. Devolver o manifesto assim que existir o primeiro segmento, sem esperar a
   janela completa, e subir o prazo do `tryNative` só na primeira tentativa.
4. Pré-aquecer a sessão ao focar/abrir o card do canal.

Medir antes: registrar no backend o tempo de cada etapa (probe, primeiro
segmento) para saber qual domina.

### O que já se sabe

- No Safari todo HLS/MPEG-TS vai direto para `/stream-transcode`
  (`VideoPlayer.tsx:669–697`), que usa ffmpeg para segmentar em HLS `.ts`.
- O print do ESPN 01 FHD mostra o player **pausado** (ícone de play) e não em
  erro.
- `tryNative` chama `video.play().catch(() => {})` e engole a rejeição.
- O `play()` acontece depois de `await` do probe HTTP, ou seja, fora do gesto
  do toque. O iOS só permite autoplay com som dentro do gesto; fora dele exige
  `muted`. A preferência `iptv_muted` vem do `localStorage` e por padrão o
  vídeo não é mudo.
- No container, a sessão de transcode do ESPN (`9d2faa383a56158e`) gerou 21
  segmentos (~63 s) e parou às 21:22 com o último segmento parcial. O
  `ffmpeg` roda com `-loglevel error` e `stderr=DEVNULL`, então não há registro
  do motivo.
- O servidor não loga requisições, então não dá para ver se o Safari pediu
  `/stream-seg` depois do primeiro manifesto.

### Hipóteses, em ordem de probabilidade

1. **Autoplay bloqueado** (`NotAllowedError`): o iOS desenha o primeiro frame
   e pausa. Quando o usuário toca play segundos depois, a janela live
   (`hls_list_size 6` × 3 s = 18 s, com `delete_segments`) já apagou os
   segmentos pedidos, e o player fica preto.
2. **ffmpeg morre em silêncio** (origem cai, `-c:v copy` com bitstream que o
   segmentador rejeita). A sessão continua no dicionário e o manifesto parado
   faz o Safari esperar para sempre.
3. **Manifesto sem `#EXT-X-PLAYLIST-TYPE` e descontinuidades**: quando ffmpeg
   reinicia ou o `-c:v copy` corta em GOP irregular (vide `EXTINF` 2 s/4 s
   alternados na sessão `058a5e…`), o Safari pode travar o decode.

### Ações

1. **Diagnóstico primeiro** (sem mudar comportamento):
   - Ligar o Web Inspector do Safari (iPhone → Ajustes → Safari → Avançado →
     Web Inspector; Mac não disponível, então usar a alternativa abaixo).
   - Como não há Mac: enviar eventos do `<video>` (`play` rejeitado com
     `err.name`, `stalled`, `waiting`, `error` com `video.error.code`) para
     um endpoint de log do backend já usado pelo `diag.html`, ou exibi-los no
     painel de debug.
   - No backend, gravar o `stderr` do ffmpeg em
     `sess_dir/ffmpeg.log` e o `returncode` quando a sessão morrer.
2. **Autoplay (hipótese 1)**: em `tryNative`, tratar `NotAllowedError`:
   tentar de novo com `video.muted = true` e mostrar botão "Ativar som".
   É o mesmo padrão do Netflix/YouTube no iOS. Também registrar o motivo em
   `connectionNote` como o caminho mpegts já faz (`VideoPlayer.tsx:515`).
3. **Janela live (hipótese 1)**: aumentar `IPTV_TRANSCODE_HLS_KEEP` para
   ~10 e manter os segmentos por mais tempo com `-hls_delete_threshold`, para
   que um play atrasado ainda encontre a borda.
4. **ffmpeg morto (hipótese 2)**: `transcode_proxy_response` já checa
   `proc.poll()` só durante a espera inicial. Checar também nos refreshes de
   manifesto e responder 502, para que o `error` do `<video>` dispare e o
   fallback/mensagem apareça em vez de tela preta.
5. **Estabilidade (hipótese 3)**: adicionar `-hls_flags +independent_segments`
   e `program_date_time`; se o diagnóstico mostrar descontinuidade, forçar
   recodificação quando o GOP for irregular.
6. Validar também o botão "Testar novamente" e troca de fonte: hoje cada
   troca pode abrir uma sessão ffmpeg nova sem encerrar a anterior até o TTL de
   120 s. No iPhone com trocas rápidas isso soma processos (`pgrep` mostrou
   uma sessão viva sem segmentos). Encerrar a sessão anterior ao trocar.

### Verificação

- Testes pytest para: sessão morta devolve 502; log do ffmpeg criado.
- Vitest para: `NotAllowedError` em `tryNative` repete com `muted`.
- Manual no iPhone: ESPN 01 FHD, um canal HEVC e um MPEG-TS cru, cada um por
  5 minutos; trocar canal 5 vezes seguidas.

---

## F4 — Tudo grande demais no celular (referência: Netflix)

> Implementado em 2026-11-01 (itens 1–5, 7, 8 e 10; o 6 já tinha saído com a
> nova tela inicial). Grade em 3 colunas no celular e 5 deitado, card compacto,
> Cinema em 3 colunas, filtros numa linha, barra de abas inferior, player com
> linha do tempo acima dos botões e sem volume no toque, iPad com trilho de
> ícones e 4 colunas. Item 9 (drawer de VOD) ficou como estava. Verificado por
> emulação em 375×812, 812×375, 810×1080, 1180×820 e 1280×800.

### Medições (Chrome, 375×812, UA de iPhone)

- Sem overflow horizontal (`scrollWidth = 375`), então é escala, não quebra.
- Cards de canal em 2 colunas, ~200×270 pt cada: 3 canais por tela.
- Título do card 24 px, chips ("Filmes", "br-cinedos") com altura ~40 px.
- Busca inline com 48 pt de altura; chips de filtro com ~48 pt.
- Landing do Hub: título `text-3xl`, cards de plataforma com ~270 pt de altura.
- O Netflix no mesmo aparelho mostra ~9 pôsteres por tela em fileiras
  horizontais roláveis de ~110 pt de largura.

### Ações

1. **Tokens de escala por breakpoint** em `index.css` (`:root` já existe e já
   há `--page-pad`): definir `--card-w`, `--row-gap`, `--title-size` com
   valores para `<640`, `640–1023`, `≥1024`. O desktop mantém os valores
   atuais; só o mobile e o tablet encolhem.
2. **Fileiras horizontais no mobile** (`CategoryRow.tsx`): no celular usar
   `flex overflow-x-auto snap-x` com cards de ~40% da largura (2,5 visíveis,
   indicando rolagem), como no Netflix. O grid atual continua em `≥ md`.
3. **ChannelCard compacto** no celular: logo 16:10 menor, título `text-sm`,
   esconder a linha categoria+fonte (fica no drawer de detalhe), badges
   `SD/FHD`/bandeira/validado menores e agrupados num só chip, favorito como
   ícone de 32 pt sem fundo.
4. **Grade de VOD** (`CinemaPanel.tsx:233`): `grid-cols-3` no celular em vez
   de 2 (pôster 2:3 cabe bem com ~110 pt), `sm:grid-cols-4`.
5. **Cabeçalho de categoria**: título `text-xl` no celular; busca e chips de
   filtro com altura 36 pt; chips em rolagem horizontal numa linha.
6. **Landing do Hub** (`HubPanel.tsx`): no celular pular direto para a
   biblioteca ou reduzir o hero (logo 64 pt, título `text-2xl`) e mostrar os
   cards de plataforma como lista compacta.
7. **Navegação inferior no celular** (opcional, maior impacto): tab bar fixa
   com Início / Ao vivo / Filmes / Buscar, com `pb-safe`, substituindo o
   hambúrguer como navegação principal abaixo de 640 px. O `Sidebar` continua
   em tablet e desktop. Isso também elimina o problema de alcançar o menu no
   topo com uma mão.
8. **Player**: em portrait, vídeo 16:9 no topo e controles abaixo (hoje os
   controles ficam a 1500 pt do vídeo); em landscape, fullscreen com controles
   sobrepostos. Botões de 44 pt (mínimo da Apple), não 56.
9. **Drawer de detalhe VOD**: pôster menor (hoje ocupa metade da tela),
   título `text-2xl`, botão principal "Assistir" fixo no rodapé com `pb-safe`.
10. **Tablet (iPad portrait 768–1023)**: 4–5 colunas no grid e sidebar
    recolhida em ícones (`ipadLandscape:w-20` já existe; estender para
    `md`).

### Verificação

- Snapshots visuais com o Chrome DevTools MCP em 375×812, 390×844,
  768×1024, 1024×768 e 1440×900, antes e depois, para garantir que o desktop
  não muda.
- `npm run lint && npm run typecheck && npm run test:coverage && npm run build`
  em `apps/hub`.
- Manual no iPhone XS e num iPad.

---

## Fora do escopo, mas encontrado durante a análise

- **Segurança**: o `tailscale serve status` mostra **Funnel ligado** em
  `https://archlinux.<tailnet>.ts.net` (porta 443 → gateway 8080). Isso expõe
  o Hub à internet pública, não só à tailnet. `/stream-transcode` inicia um
  ffmpeg por requisição, o que permite esgotar CPU remotamente. Se o acesso é
  só do seu iPhone, use a porta 8443 (tailnet only), que já está configurada,
  ou desligue o Funnel com `tailscale funnel --https=443 off`.
- A memória "Playwright no venv" está desatualizada: o `.venv` não tem
  `playwright` instalado.

## Gates por fase

| Fase | Arquivos | Gates |
| --- | --- | --- |
| F1 | `apps/hub/**` | lint, typecheck, test:coverage, build |
| F2 | `src/`, `tests/`, `apps/hub/**` | ruff check/format, mypy, pytest com cobertura ≥ 93%, gates do Hub |
| F3 | `src/`, `tests/`, `apps/hub/**` | mesmos de F2 |
| F4 | `apps/hub/**` | gates do Hub |

Deploy: o backend roda no container `streamworks-control-room-1`, que precisa
ser reconstruído para F2 e F3. O `vod.db` só ganha o índice novo no próximo
build do catálogo VOD.
