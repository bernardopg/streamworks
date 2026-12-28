# Design do app Android: celular e TV com acabamento de streaming premium

Status: aberto em 2026-12-04. Tarefas no épico
[`UX-00`](../../.tasks/android/UX-00-android-premium-design.md) (milestone
M4, junto com o épico de TV `ATV-00`). Este documento guarda a auditoria, os
princípios, o design system e as metas; o checklist fica nas tarefas.

## Objetivo

O app Android deve ter o acabamento dos grandes serviços de streaming
(Netflix, Prime Video, Max): a capa vende o conteúdo, a navegação some, cada
tela tem uma ação principal óbvia, e nada engasga. O padrão de qualidade é a
referência; o desenho é do StreamWorks (identidade violeta sobre preto, logo
e tipografia próprias). Nenhuma marca, arte ou layout de terceiros é copiado.

O mesmo design system atende celular, tablet e TV: os componentes são
os mesmos, muda a densidade e o modo de entrada (toque ou D-pad, ver
[android-tv-plan.md](android-tv-plan.md)).

## Auditoria (2026-12-04)

Emulador de celular API 37 (1080×2400, 420 dpi), build debug, catálogo com
30.513 canais de 113 fontes, e emulador Android TV API 24 (1280×720).

| # | Tela | Problema | Efeito |
| --- | --- | --- | --- |
| 1 | Início | O indicador de sincronização fica por cima do título e corta "StreamWorks" | parece defeito; animação ociosa gasta quadros |
| 2 | Início | O herói é uma faixa violeta lisa de ~1/5 da tela, com logo pequeno à esquerda e texto alinhado à direita | sem impacto; no TV fica espremido; resolvido na UX-04 e na ATV-05 |
| 3 | Início | O mesmo canal aparece no herói, em "Em Destaque" e em "Esportes" seguidos | catálogo parece pobre e repetitivo; resolvido na UX-04 |
| 4 | Cartões | Subtítulo repete o nome em caixa alta ("SportyNet / SPORTYNET") | ruído; ocupa linha que podia ter o programa atual |
| 5 | Cartões | Logo recortado num quadrado dentro do cartão, com selos ("FHD", "9 fontes") por cima do logo | logos cortados e poluídos |
| 6 | Cabeçalho | Três botões redondos iguais (menu, busca, atualizar) e uma linha técnica ("30513 canais · 113 fontes · 50d") | aparência de ferramenta, não de produto |
| 7 | Navegação | Drawer lateral como navegação principal, misturando "Operações" com Favoritos e categorias | quem assiste vê telas de operação; resolvido na UX-05 com barra inferior e Configurações |
| 8 | Ficha | Fontes exibidas pelo nome técnico (`br-xxxx-03`) | exposição de detalhe interno; não ajuda a escolher |
| 9 | Ficha | Bottom sheet com metade da tela; sem fundo, sem programa atual | sem contexto para decidir assistir |
| 10 | Geral | Chips de categoria com contagens grandes ("Todos 20982") | número não ajuda a escolher |
| 11 | TV | Layout do celular esticado; foco invisível; ficha sem foco | ver [android-tv-plan.md](android-tv-plan.md) |

Linha de base de desempenho a medir em UX-01 (release, Moto G7 e caixa de
referência): abertura a frio, quadros lentos rolando a tela inicial, PSS.
No emulador de celular (debug) a abertura levou 2,4 s (`TotalTime`), número
que não vale como meta porque debug e emulador distorcem.

## Princípios

1. **Conteúdo primeiro.** A capa (herói e cartões) ocupa a maior parte da
   tela; cromo e texto técnico saem do caminho.
2. **Uma ação principal por tela.** "Assistir" é sempre o botão mais forte;
   o resto é secundário ou fica no menu.
3. **Hierarquia por tipografia e espaço**, não por caixas e bordas.
4. **Canal não tem pôster, e tudo bem.** Logo sobre fundo gerado da cor do
   próprio logo, com gradiente: bonito e consistente sem arte externa.
5. **Movimento com propósito.** Transições curtas que explicam de onde vem a
   tela; nada animando à toa.
6. **Rápido em aparelho fraco.** Cada efeito tem versão barata para o tier
   `LOW`; o visual degrada com elegância, não quebra.
7. **Operação não é produto.** Diagnóstico, fontes e sincronização ficam em
   Configurações, longe da navegação de quem assiste.

## Design system v2

### Tokens em uso (UX-02)

A fonte dos valores é o pacote `com.streamworks.android.ui.theme`.
`SW` é um apelido de `CinemaColors`. Os componentes antigos e novos leem a
mesma paleta. A elevação muda a luminância do fundo, sem acrescentar sombras.

| Grupo | Valores atuais |
| --- | --- |
| Camadas | `Ink` #06060B, `Surface` #0D0D18, `Elevated` #15152A e `Dialog` #171529. Para o vidro, `GlassFill` e `GlassFillStrong` sobre a camada da tela. |
| Texto | `TextPrimary` #F6F4FF, `TextSecondary` #CDC6E8, `TextMuted` #8E86B0 e `TextFaint` #5B5580. Consulte as lacunas de contraste antes de reutilizar um par. |
| Acentos | `Violet` para a ação principal, `VioletSoft` para destaque, `Emerald` para qualidade, `Rose` para erro e `Amber` para aviso. |
| Tipografia | `MaterialTheme.typography` recebe a escala de `theme/Type.kt`. Space Grotesk em display 40/32, headline 26/22 e title 18/15 sp. Manrope em body 15/13 e label 13/11/10 sp. Os demais estilos continuam com os padrões do Material 3. |
| Espaço | `Space.dp4`, `dp8`, `dp12`, `dp16`, `dp20`, `dp24`, `dp32`, `dp48` e `dp56`. A escala serve para recuos e intervalos. |
| Forma | `Radius` em dp inteiros para fundo, recorte e foco. Badge 6, Small 8, Chip 10, Poster 12, Card 14, Panel 16 e Sheet 18. Pílulas usam `CircleShape`. |
| Movimento | `Motion` mantém a entrada de imagens em 160 ms, o brilho em 1.300 ms com `FastOutSlowInEasing`, a rotação do herói em 5.200 ms no toque e 7.000 ms na TV. A mola de pressão mantém amortecimento 0,55 e rigidez 620. |

### Densidade e aparelho

`StreamworksApp` fornece `LocalDensityClass` junto de `LocalDeviceProfile`.
`densityClassFor` recebe a largura disponível da janela em dp antes da escala
da TV. Até 599 dp a classe é `COMPACT`. A partir de 600 dp é `MEDIUM`.
`FormFactor.TV` sempre resulta em `TV`, inclusive em janela estreita.
A classe descreve espaço, o perfil descreve capacidade. O perfil conserva
2, 3, 4 e 5 colunas nos intervalos iniciados em 0, 600, 840 e 1.100 dp.
No LOW o esqueleto fica sólido, a capa usa uma cor, o herói não gira
sozinho e a escala da pressão é 0,7. O foco e a entrada continuam a cargo
de `LocalFormFactor`, `CardRow` e `TvFocusMargin`.

### Componentes em uso e prévias

| Uso | Componente de produção |
| --- | --- |
| Cabeçalho e destaque | `TopBar`, `HeroCarousel` no toque e `HeroTv` no controle |
| Fileira e cartões | `CategoryRail` usa `PosterCard`. A TV usa `ChannelAspect.WIDE` (16:9) e o toque mantém `TOUCH` (16:10). `VodPoster` usa 2:3 no Cinema. |
| Ações | `PlayerTextButton` com `primary = true` ou `false` no player. A ficha mantém `PlayButton`. |
| Filtros e selos | `CategoryChip`, `QualityBadge` e `CountryBadge` |
| Espera, vazio e erro | `ShimmerRail`, `EmptyState` e `SyncErrorBanner` com nova tentativa |

Exemplos dentro de uma composição que já recebe o grupo e as ações da tela:

```kotlin
Column(verticalArrangement = Arrangement.spacedBy(Space.dp12)) {
    Text("Em destaque", style = MaterialTheme.typography.titleLarge, color = SW.TextPrimary)
    PosterCard(group, favorite, onOpen, onFavorite, aspect = ChannelAspect.WIDE)
    PlayerTextButton(Icons.Filled.PlayArrow, "Assistir", primary = true, onClick = onPlay)
    PlayerTextButton(Icons.Filled.Close, "Fechar", primary = false, onClick = onClose)
}
```

Em `ScreenPreviews.kt`, abra `HeroPreview`, `CardsPreview`, `ActionsPreview`
e `StatesPreview` no Android Studio. Cada grupo combina 390, 840 e 960 dp
(TV) com MID e LOW, usando dados fictícios sem rede. A fileira mostra a
proporção habitual e o cartão avulso mostra 16:9 nas três larguras.

### Contraste medido

`ThemeContrastTest` compõe as transparências sobre a base indicada e calcula
a razão entre luminâncias relativas. O teste compara a razão sem arredondar
com 4,5:1 para texto comum ou 3:1 para as iniciais grandes em negrito.
A lista de exceções registra centésimos e precisa mudar quando um par for
corrigido. Os fundos de vidro abaixo usam `Ink` como base, salvo indicação.
Imagens externas, vídeo, grão, véu de foco e posições intermediárias dos
gradientes variam e exigem conferência visual.

| Texto e fundo | Razão abaixo de AA |
| --- | --- |
| `TextMuted` no indicador de estatísticas, vidro sobre `Elevated` | 4,30:1 |
| `TextFaint` no título da folha sobre `Surface` | 2,81:1 |
| `TextFaint` em “Denunciada”, vidro sobre `Surface` | 2,35:1 |
| `TextFaint` nas qualidades da busca sobre vidro forte | 2,25:1 |
| `TextFaint` na inicial grande do VOD sobre `Elevated` | 2,61:1 |
| `TextFaint` na contagem do chip sobre duas camadas de vidro | 2,02:1 |
| Branco a 70% na contagem selecionada sobre `Violet` | 3,58:1 |
| Branco a 92% nas iniciais grandes sobre #0EA5A4 | 2,79:1 |
| Branco a 92% nas iniciais grandes sobre #14B8A6 | 2,31:1 |

### Diferenças preservadas

- Os recuos de 2, 3, 5, 6, 7, 9, 10, 11, 14, 18, 22 e 26 dp continuam
  locais. A fileira conserva 18 dp de margem e 12 dp de intervalo.
  Sobram medidas específicas como 28 dp no rodapé de estatísticas, 36 dp
  no player e 27 dp de segurança vertical na TV.
- Os raios de 2, 4, 5, 11, 13, 20, 22 e 24 dp e os raios calculados pela
  arte continuam locais. O pôster de canal usa 14 dp e o foco externo 16 dp.
  O esqueleto continua em 16:10 inclusive na TV.
- O código de pareamento conserva 44/52 sp e espaçamento de 4 sp. Os véus
  pretos e o flash branco do player dependem do vídeo. A navegação e a
  margem do herói de toque continuam usando a menor largura de tela para
  evitar troca de layout ao girar o celular.
- A família única, os raios de 8/12 dp para cartão e folha, os tempos de
  150/250/350 ms e as curvas enfatizadas são metas de redesenho. Não houve
  arredondamento das medidas atuais para atingir essas metas.

### Componentes planejados

- **Herói:** full-bleed, ~56% da altura no celular retrato e 60% na TV;
  fundo (backdrop do VOD ou arte gerada do logo), gradiente para o `bg` na
  base e na lateral, logo ou título, uma linha de metadados (ao vivo,
  qualidade, programa atual), "Assistir" primário e "Minha lista"
  secundário; indicadores discretos de página.
- **Cartão de canal (16:9):** arte gerada do logo, logo centralizado sem
  recorte, selo "AO VIVO" ou qualidade discreto num canto; abaixo, nome e
  programa atual do EPG (ou categoria). Sem subtítulo repetido.
- **Cartão de VOD (2:3):** pôster, título só quando não houver arte com
  título; barra de progresso em "Continuar assistindo".
- **Fileira:** título à esquerda, "Ver tudo" à direita, rolagem horizontal
  com o próximo cartão aparecendo; nenhum canal repetido entre fileiras
  vizinhas da mesma tela.
- **Página de detalhes:** tela cheia com backdrop, título, metadados, EPG
  agora/a seguir com barra de progresso, "Assistir" primário, fontes como
  "Fonte 1 · FHD · estável" (o nome técnico fica no diagnóstico), séries com
  temporadas e episódios, "Mais como este".
- **Barra inferior (celular):** Início, Ao vivo, Filmes e Séries, Minha lista,
  Buscar. Tablet usa trilho lateral; TV usa o trilho com foco.
- **Cabeçalho:** logo e avatar/ajustes, transparente sobre o herói e sólido
  ao rolar; sincronização vira um indicador discreto (ponto ou barra fina)
  com prazo, nunca sobre o título.
- **Estados:** esqueleto estático no `LOW` e com brilho suave nos demais;
  vazio, erro e offline com mensagem curta e ação ("Tentar de novo").

### Arte gerada para canais

Cor dominante e cor secundária extraídas do logo (cálculo próprio sobre o
bitmap pequeno que o Coil já baixa, sem dependência nova), cacheadas por URL
de logo. O fundo do cartão e do herói é um gradiente dessas cores com
ruído leve, e o logo fica sobre uma "placa" com margem segura. Sem logo:
monograma do nome sobre a cor da categoria.

## Desempenho

| Métrica | Celular (Moto G7, release) | TV (caixa de referência, release) |
| --- | --- | --- |
| Abertura a frio até a tela inicial | ≤ 1,2 s | ≤ 1,5 s |
| Quadros lentos rolando a tela inicial | ≤ 5% | ≤ 10% |
| p90 do tempo de quadro | ≤ 16 ms | ≤ 33 ms |
| PSS na tela inicial com catálogo | ≤ 250 MB | ≤ 200 MB |
| Toque/tecla até a página de detalhes | ≤ 150 ms | ≤ 200 ms |

Como chegar lá: Baseline Profile (UX-10, compartilhado com a TV),
recomposição mínima (chaves estáveis, estado de rolagem lido só no draw),
imagens no tamanho do cartão, arte gerada cacheada, nenhum efeito caro
(blur, `RenderEffect`, sombras grandes) no tier `LOW`, e telas montadas sob
demanda. Medir com Macrobenchmark (abertura e rolagem) no emulador do CI e
em aparelho físico.

## Verificação de cada entrega

1. Capturas antes e depois no celular (1080×2400), tablet (paisagem) e TV
   (1280×720), tema escuro, fonte 1,3×, conteúdo longo.
2. Gravação do fluxo e contagem de quadros (60 fps sem quedas no celular).
3. Macrobenchmark de abertura e rolagem sem regressão.
4. Nenhum dado real de fonte, servidor ou credencial nas capturas versionadas.
