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

### Tokens

| Grupo | Tokens |
| --- | --- |
| Cor | `bg` (preto quente), `surface1..3` (elevação por luminância, não sombra), `onSurface` alto/médio/baixo, `brand` (violeta), `live` (vermelho), `success`, `warning`; contraste AA para todo texto |
| Tipografia | `display` (herói), `headline` (título de tela), `title` (fileira), `cardTitle`, `body`, `label`, `caption`; família única com dois pesos; números tabulares no player |
| Espaço | escala de 4 dp (4, 8, 12, 16, 24, 32, 48); margem lateral 16 dp no celular, 24 dp no tablet, 48 dp na TV |
| Forma | raios 8 (cartão), 12 (sheet), pílula (botão e chip) |
| Movimento | 150 ms (foco, pressão), 250 ms (entrada de componente), 350 ms (troca de tela); curvas `emphasized`; tudo escalado por `animationsScale` do tier |
| Densidade | `compact` (celular), `medium` (tablet), `tv` (10-foot): define tamanho de cartão, colunas e tipografia |

### Componentes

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
