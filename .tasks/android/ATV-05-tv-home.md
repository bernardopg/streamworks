---
id: ATV-05
title: "Tela inicial 10-foot: trilho de navegação, herói e fileiras"
status: In Progress
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S04
tags: [android, tv, ui, design]
related_tasks: [ATV-03, ATV-09, UX-02, UX-04, UX-05]
last_updated: 2026-12-28
---
## Descrição

A TV usa o layout do celular esticado: o herói espreme logo e texto numa
coluna à esquerda, o carrossel troca de canal sozinho com o foco nele (OK
abre outro canal) e a grade larga deixa logos pequenos e muito vazio. Desenho
completo (trilho, overscan, escala por largura, tipografia) no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [ ] Usar os componentes e tokens do design system v2 ([UX-02](UX-02-design-system-v2.md)) na densidade `tv`; nada de componente exclusivo da TV sem motivo.
- [x] Trilho de navegação lateral na TV (Início, Ao vivo, Filmes, Séries, Favoritos, Buscar, Configurações), recolhido em ícones e expandido com foco.
- [x] Área segura: 48 dp nas laterais e 27 dp em cima e embaixo, aplicada no `safeAreaPadding` só na TV.
- [x] Escala de medidas e tipografia derivada da largura (960 dp e 1280 dp com o mesmo enquadramento).
- [x] Herói em layout de TV (`HeroTv`): logo à direita, texto e ações à esquerda, no topo da tela. O auto-avanço pausa com foco e fica desligado no tier `LOW`, onde também não há crossfade (`heroAutoAdvance`).
- [x] Fileiras horizontais (`LazyRow`) de cartões 16:9 com "agora/a seguir" quando houver EPG; cartão focado sempre inteiro na tela.
- [x] Foco inicial no "Assistir" do herói; cada fileira lembra o último item (`focusRestorer`). O foco inicial vai ao "Assistir", uma vez por sessão, sem roubar o foco quando a lista rola. Conferido na caixa em 2026-12-05: descer para Esportes, andar três cartões e subir devolve o foco ao cartão de antes em "Em Destaque".
- [x] Voltar na raiz pede confirmação ("Aperte voltar de novo para sair", 3 s). Com uma categoria aberta, o voltar volta a "Todos".
- [x] Capturas antes/depois em 960×540 e 1280×720 dp.

## Critérios de aceite

- [ ] Do herói ao canal tocando em ≤ 5 teclas, gravado no emulador e na caixa. — Medido na caixa em 2026-12-28: de um favorito do Início ao canal tocando, 2 teclas; do Início ao primeiro canal do Ao vivo, 6, porque a ficha do canal vem antes do player. Com o guia no ar, o Ao vivo abre nas fileiras de programas, e não no herói; por isso o caminho a partir do herói não foi medido. Falta decidir se o critério passa a valer para o Início.
- [x] Herói parado enquanto focado; OK abre o canal mostrado.
- [ ] Nenhuma tela do celular muda (snapshots).

Andamento (2026-12-04, na ATV-03): o herói já pausa enquanto há foco dentro dele e o D-pad chega direto ao "Assistir". Falta o layout de TV e desligar o auto-avanço no tier `LOW`.

Andamento (2026-12-04, PR da ATV-06/07/10): herói de TV, área segura e
confirmação de saída feitos e conferidos na caixa MXQ. Faltam o trilho
lateral, a escala por largura, as fileiras 16:9 com EPG, o `focusRestorer`
por fileira e as capturas antes e depois.


Andamento (2026-12-05): o cartão de canal da TV passou a ter 180 dp (6 por
fileira em 1280×720), sem botão de favorito (só o coração quando já é
favorito) e sem a linha de subtítulo; o contorno de foco ganhou folga para
não cortar o título. As iniciais de reserva ignoram palavras que começam
com pontuação ("ESPN (1080p)" virava "E(") e a contagem diz "1 fonte" em
vez de "1 fonte(s)". Medições na [ATV-09](ATV-09-perf-memory-1gb.md).

Andamento (2026-12-05, depois do catálogo com orçamento): na tela inicial
as fileiras não repetem os canais de "Em Destaque", e o chip "Todos" mostra
os canais publicados (46006), não a soma das categorias (83066). Faltam o
trilho lateral, a escala por largura, as fileiras 16:9 com EPG e as
capturas antes e depois.


Andamento (2026-12-06): Cinema e a nova tela Estatísticas conferidos na caixa
MXQ pelo controle: o foco entra nas telas, volta ao pôster ao fechar a ficha e
ao botão de busca ao fechar a busca; o voltar do player retorna à ficha. A
gaveta e os controles do player respeitam a margem de overscan. Os selos do
cartão ficam numa faixa abaixo do logo. Celular conferido no emulador (o
Moto G7 não estava conectado).

## Notas

- 2026-12-13, caixa, release 1.24.0: a tela inicial da TV ainda é a do celular (menu hambúrguer, chips de categoria, ficha em folha inferior), sem trilho lateral nem programação nos cards. Capturas em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md). Os defeitos pontuais foram para a [ATV-16](ATV-16-tv-home-defects.md); a programação e o destino "Ao vivo" para a [ATV-17](ATV-17-hub-parity-live-home.md).

- 2026-12-26, emulador API 24: trilho lateral de sete destinos (ícones, abre
  com foco), cartões 16:9 com "Agora" e "A seguir" quando há guia e escala
  pela largura, conferidos em 960×540 e 1280×720 dp. Um OK no herói abre o
  canal. O realce do foco deixou de sobrar em cantos quadrados fora do
  contorno. `TvFocusTest`: 17 casos. Falta a gravação na caixa.

- 2026-12-28: do Início ao canal tocando em 3 teclas, em teste Compose. Falta gravar na caixa.
