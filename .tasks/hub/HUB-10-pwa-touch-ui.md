---
id: HUB-10
title: "PWA no toque: player em pé, gestos, busca e navegação no celular e no tablet"
status: To Do
assignee: bernardopg
parent: HUB-00
priority: High
milestone: M7
sprint: S02
tags: [hub, pwa, ios, ux, player]
related_tasks: [HUB-02, HUB-08]
last_updated: 2026-12-15
---
## Descrição

Revisão do PWA com toque, em 2026-12-13, com perfil de iPhone e de iPad em
retrato e paisagem. Dois defeitos e uma lista de pontos fracos:

- Com os controles do player escondidos, os botões do topo (menu, minimizar,
  fechar) seguiam recebendo o toque: um toque no canto do vídeo fechava o
  player.
- Em tela de 375 pt a barra da busca espremia a lupa a zero e cortava o botão
  de fechar na borda.
- Em pé, o vídeo era uma faixa entre duas áreas pretas; programação e fontes
  ficavam escondidas na gaveta.
- Pausar ficava só no canto inferior esquerdo; não havia gesto nenhum.
- O "buscar" do teclado virtual tocava o primeiro resultado; o campo corrigia
  e capitalizava nomes de canal; não havia botão de limpar.
- O menu repetia a marca, a busca e os destinos que já estão na barra de
  abas; no celular deitado a barra de título e a barra de abas tomavam um
  terço da altura.

## Passos de implementação

- [x] Controles escondidos não recebem toque: a barra do topo e os botões
      centrais usam `invisible` junto com a opacidade.
- [x] Player em pé (largura até 1024 pt): vídeo 16:9 no topo e, abaixo,
      título, programação, fontes, conexão e recarregar. A gaveta fica para
      paisagem e desktop; o erro mantém a tela cheia.
- [x] Toque: pausar no centro, voltar e avançar 10 s em filme (botões e dois
      toques no lado), deslizar na vertical para trocar de canal no ao vivo.
- [x] Busca: `min-w-0` no campo, `enterKeyHint`, sem capitalização nem
      correção, Enter recolhe o teclado, tocar na lista recolhe o teclado,
      botão de limpar, "Fechar" por extenso, estado vazio sem atalho de
      teclado.
- [x] Menu no celular sem a marca, sem a busca e sem Hub, Ao vivo e Cinema.
- [x] Celular deitado sem a barra de título (`--titlebar-height`, variante
      `squat`).
- [x] Janela do ao vivo normalizado de 18 s para 30 s
      (`IPTV_TRANSCODE_HLS_KEEP` 10): o player da Apple tocava a 2 a 9 s da
      borda.
- [x] Folha de opções dos filtros visível no celular: o esmaecer da faixa
      virou uma camada por cima, sem `mask-image`.
- [x] Vitrine "Em Destaque" devolve os países dos canais, para o filtro País.
- [x] Mini-player no celular como barra acima das abas (`data-dock`), abaixo
      das folhas.
- [x] Alvos de 44 pt: opções de filtro, seletor de fontes, chip de fontes no
      iPad.
- [x] Operações no celular: fora do Electron o menu mostra Estatísticas e a
      rota de Operações abre só o painel de estatísticas (decisão do dono em
      2026-12-13: o PWA não opera o pipeline, como o app Android). Emoji e
      símbolos trocados por ícones do `lucide-react` em toda a interface;
      país vira sigla ISO.
- [x] Menu fechado no celular fica `inert`.
- [x] Busca única com escopos (Ao vivo, Filmes, Séries); resultados do Ao
      vivo agrupados por canal; "Carregar mais" além de 60; série abre a
      ficha no Cinema.
- [x] Canais vizinhos ("Outros canais") no painel do canal.
- [x] Busca termina onde o teclado virtual começa (`visualViewport`).
- [x] Início só com favoritos e assistidos recentemente; "Continuar
      assistindo" redesenhado no Cinema.
- [x] Coração do card: a camada do ícone de play cobria o botão e o toque
      abria o player. Favorito feito num card avulso (recentes, busca) segue
      marcado depois que o backend troca a fonte pela chave do grupo.
- [x] Fileira de canais com folga para o anel de foco e a borda do card.
- [x] Logo com host fora do DNS: 502 com memória de dez minutos no proxy e
      memória de falha por sessão no Hub.

- [x] Aba Ao vivo abre a página do guia ("No ar agora"): esportes no ar,
      próximos programas de esporte e programação por categoria, pela rota
      `/api/guide/now`; "Em Destaque" volta ao menu como categoria.

## Critérios de aceite

- [x] Testes do Hub cobrem cada comportamento novo (`VideoPlayer.test.tsx`,
      `SearchOverlay.test.tsx`): controles invisíveis, layout em pé, pausa
      central, dois toques, deslizar, Enter no toque, limpar.
- [x] Roteiro com toque emulado (Chromium, perfis 375×635, 724×375, 768×1024
      e 1024×768): o toque no X escondido não fecha o player, nenhum alvo de
      toque visível abaixo de 44 px no player e na busca.
- [x] Segunda fatia, com toque emulado (Chromium, 375×724 e 768×1024): o
      toque no coração de um recente favorita sem abrir o player e o segundo
      toque desfaz; busca "ufc" devolve 13 cards; Filmes e Séries buscam no
      VOD e a série abre a ficha; menu com Estatísticas; "Outros canais" no
      player em pé; nenhum emoji no texto das telas; sem rolagem horizontal.
- [x] Safari do simulador de iPhone: início, busca e teclado conferidos em
      captura. O simulador não reproduz vídeo nesta VM, então o player em pé
      não foi visto ali.
- [ ] iPhone XS e iPad de 6ª geração físicos: player em pé, gestos, busca e
      áreas seguras conferidos pelo dono ([HUB-02](HUB-02-ios-manual-validation.md)).

## Notas

- O `status` fica `To Do` porque o S00 já ocupa o WIP; a primeira fatia entrou
  fora de sprint, a pedido do dono, em 2026-12-13.
- `Done` só com os passos abertos resolvidos ou descartados e a validação
  física feita.
- 2026-12-15: página "Ao vivo", busca única, player em pé e mini-player
  conferidos no Safari de um iPhone simulado (iOS 27.2), com capturas em
  [web-ios.md](../../docs/platforms/web-ios.md). Saiu daí a correção do
  painel da busca com o teclado aberto ([BUGS](../testing/BUGS.md)). O
  critério dos aparelhos físicos continua aberto.
- 2026-12-15: revistos os três pontos da conferência no simulador: card de
  "Ao vivo" com programa encerrado (corrigido), título cortado na busca de
  filmes (corrigido) e o toque rápido no minimizar (não confirmado; depende
  de iPhone físico). O roteiro do simulador ficou em
  [web-ios.md](../../docs/platforms/web-ios.md).
