# Plano Responsivo do App Electron para iPad 6a Geracao

Este documento e a fonte de verdade para a melhoria da interface React/Electron do
Streamworks em tablets, com foco no iPad 6a geracao rodando iPadOS 17.7.11.
Qualquer agente que continuar esta tarefa deve comecar por aqui.

## Alvo

- Dispositivo principal: iPad 6a geracao.
- Viewports de referencia:
  - Retrato: `768 x 1024` CSS px.
  - Paisagem: `1024 x 768` CSS px.
- Superficie real:
  - Electron no desktop.
  - Web/PWA em iPadOS, porque Electron nao roda no iPad.
- Principio de UX: touch-first no tablet, sem depender de hover.

## Objetivo de Produto

Deixar o frontend mais responsivo, dinamico e agradavel em telas de tablet sem
prejudicar o uso desktop. A interface deve parecer planejada para iPad: densa o
suficiente para navegar muitos canais, mas com alvos de toque confortaveis,
hierarquia clara, player acessivel e sem desperdicio de altura.

## Arquivos Principais

- `app/tailwind.config.ts`
- `app/src/renderer/src/index.css`
- `app/src/renderer/src/App.tsx`
- `app/src/renderer/src/components/TitleBar.tsx`
- `app/src/renderer/src/components/Sidebar.tsx`
- `app/src/renderer/src/components/Hero.tsx`
- `app/src/renderer/src/components/StatusOverview.tsx`
- `app/src/renderer/src/components/CategoryRow.tsx`
- `app/src/renderer/src/components/CategoryGrid.tsx`
- `app/src/renderer/src/components/ChannelCard.tsx`
- `app/src/renderer/src/components/SearchOverlay.tsx`
- `app/src/renderer/src/components/VideoPlayer.tsx`
- `app/src/renderer/src/components/SettingsPanel.tsx`
- `app/src/renderer/src/components/PipelinePanel.tsx`
- `app/src/renderer/src/components/ProfilePanel.tsx`

## Diagnostico Atual

O app ja tem boas bases:

- Renderer React em `app/src/renderer/src`.
- Tailwind com breakpoints `xs`, `sm`, `md`, `lg`, `xl`, `2xl`.
- Sidebar vira drawer abaixo de `lg`.
- Cards com alvos de toque importantes em torno de 44px.
- `CategoryGrid` ja usa `auto-fill` com `clamp()`.
- Rows horizontais ja usam scroll/snap.

Problemas a resolver:

- `lg:1024px` torna a sidebar fixa no iPad paisagem, roubando largura demais.
- Muitos blocos usam dimensoes fixas: `w-72`, `w-44`, `h-32`, `min-h-[330px]`.
- Hero grande demais em telas de pouca altura.
- Acoes em cards e controles ainda dependem parcialmente de hover no desktop.
- `StatusOverview` compete com o conteudo principal logo abaixo do hero.
- Busca, player e paineis internos precisam respeitar safe areas e touch.
- Falta rotina documentada de screenshots por viewport.

## Arquitetura Responsiva Desejada

### Breakpoints

Adicionar ou revisar breakpoints pensando em tablet:

```ts
screens: {
  xs: "390px",
  sm: "640px",
  ipad: "768px",
  ipadLandscape: "1024px",
  desktop: "1180px",
  xl: "1280px",
  "2xl": "1536px",
}
```

Evitar tratar `1024px` como desktop completo. Para este app, desktop completo
com sidebar cheia deve comecar em torno de `1180px`.

### Tokens CSS

Adicionar em `index.css` tokens fluidos:

```css
:root {
  --shell-height: 100dvh;
  --page-pad: clamp(14px, 2.2vw, 28px);
  --card-min: clamp(154px, 21vw, 210px);
  --card-gap: clamp(12px, 1.6vw, 18px);
  --hero-min: clamp(230px, 32dvh, 360px);
}
```

Usar `100dvh`/`100svh` onde altura dinamica importar no iPadOS.

## Plano de Implementacao

### Fase 1: Base responsiva e shell

Arquivos:

- `app/tailwind.config.ts`
- `app/src/renderer/src/index.css`
- `app/src/renderer/src/App.tsx`
- `app/src/renderer/src/TitleBar.tsx` se necessario

Tarefas:

- Adicionar breakpoints de tablet e desktop real.
- Criar tokens globais de padding, card e altura.
- Trocar paddings fixos do shell por `var(--page-pad)`.
- Garantir `html`, `body`, `#root` com altura estavel para Electron e PWA.
- Usar sidebar fixa somente em `desktop`, nao em `lg`/`1024px`.
- Manter drawer para iPad retrato e compacto.

Resultado esperado:

- Sem overflow horizontal em `768x1024` e `1024x768`.
- Conteudo principal ganha largura util em iPad paisagem.
- Layout continua normal em desktop largo.

### Fase 2: Sidebar em tres modos

Arquivo:

- `app/src/renderer/src/components/Sidebar.tsx`

Modos:

- `drawer`: compacto, iPad retrato e telas menores.
- `rail`: iPad paisagem, largura reduzida, foco em icones/categorias.
- `full`: desktop real, sidebar atual completa.

Diretrizes:

- `drawer`: `width: min(86vw, 320px)`.
- `rail`: `72px` a `88px`, sem lista expandida de marcas por padrao.
- `full`: `288px`.
- Tudo deve abrir por toque; hover e apenas melhoria desktop.
- Marcas/categorias precisam continuar navegaveis por teclado.

Resultado esperado:

- iPad paisagem nao perde quase 30% da tela para navegacao.
- iPad retrato usa drawer confortavel.
- Desktop preserva navegacao completa.

### Fase 3: Hero e StatusOverview

Arquivos:

- `app/src/renderer/src/components/Hero.tsx`
- `app/src/renderer/src/components/StatusOverview.tsx`

Hero:

- Substituir `min-h-[330px]` por altura fluida: `min-h-[var(--hero-min)]`.
- Substituir tamanhos grandes fixos por `clamp()`.
- Em iPad retrato, priorizar titulo, qualidade e botao Assistir.
- Em telas baixas, reduzir logo/arte lateral ou esconder.
- "Copiar URL" deve virar acao secundaria/icone para reduzir ruido.

StatusOverview:

- Em iPad/compacto, virar resumo compacto ou painel colapsavel.
- Chips e metricas devem caber em uma ou duas linhas.
- Abas devem rolar horizontalmente em vez de quebrar varias linhas.

Resultado esperado:

- Primeira dobra mostra hero + parte do conteudo abaixo no iPad.
- Painel operacional nao domina a tela.

### Fase 4: Cards, rows e grid

Arquivos:

- `app/src/renderer/src/components/ChannelCard.tsx`
- `app/src/renderer/src/components/CategoryGrid.tsx`
- `app/src/renderer/src/components/CategoryRow.tsx`

Tarefas:

- Usar `aspect-ratio` para estabilizar cards.
- Trocar larguras fixas por min/max fluidos.
- Manter acoes principais visiveis em touch.
- Desativar ou suavizar `hover:-translate-y-1` em dispositivos sem hover.
- Ajustar grid:

```ts
gridTemplateColumns:
  "repeat(auto-fill, minmax(var(--card-min), 1fr))"
```

Metas:

- iPad retrato: 3 a 4 cards por linha.
- iPad paisagem: 4 a 5 cards por linha.
- Desktop: 5 a 7 cards por linha.

Resultado esperado:

- Cards nao mudam de tamanho com hover/foco.
- Textos longos nao estouram badges nem botoes.
- Swipe horizontal fica natural no iPad.

### Fase 5: Busca touch-first

Arquivo:

- `app/src/renderer/src/components/SearchOverlay.tsx`

Tarefas:

- Campo de busca sticky no topo.
- Respeitar `env(safe-area-inset-top)` e `env(safe-area-inset-bottom)`.
- Resultados com altura minima de 64px.
- Acoes favorito/play/mpv sempre visiveis em tablet.
- Atalhos de teclado devem ser secundarios em touch.
- Evitar texto instrucional ocupando area nobre.

Resultado esperado:

- Busca confortavel no iPad com teclado virtual e toque.
- Nenhum botao essencial aparece apenas no hover.

### Fase 6: Player touch-first

Arquivo:

- `app/src/renderer/src/components/VideoPlayer.tsx`

Tarefas:

- Controles com minimo de 44px.
- Botao fechar sempre acessivel.
- Drawer do player: `width: min(88vw, 360px)`.
- Safe area no topo e rodape.
- Controles devem voltar com tap/movimento e nao depender de hover.
- Em estado de erro, card central deve caber em iPad retrato.

Resultado esperado:

- Player usavel apenas com toque.
- Drawer nao cobre a tela inteira em iPad paisagem.
- Mensagens de erro e acoes ficam legiveis.

### Fase 7: Paineis internos

Arquivos:

- `app/src/renderer/src/components/SettingsPanel.tsx`
- `app/src/renderer/src/components/PipelinePanel.tsx`
- `app/src/renderer/src/components/ProfilePanel.tsx`
- `app/src/renderer/src/components/KodiPanel.tsx`

Tarefas:

- Abas com scroll horizontal.
- Textareas com altura responsiva:

```tsx
h-[min(460px,calc(100dvh-260px))]
```

- Botoes em grid adaptavel.
- Evitar card dentro de card quando o painel ja esta em uma superficie.

Resultado esperado:

- Configuracoes e pipeline continuam operaveis no iPad.
- Conteudo operacional nao exige zoom nem rolagem excessiva.

### Fase 8: Validacao visual

Rodar:

```bash
cd app
npm run typecheck
npm run test:unit
npm run dev
```

Capturar screenshots ou verificar manualmente estes viewports:

- `390 x 844`
- `430 x 932`
- `768 x 1024`
- `820 x 1180`
- `1024 x 768`
- `1366 x 768`
- `1440 x 900`

Critérios de aceite:

- Sem overflow horizontal.
- Nenhum texto sobreposto.
- Nenhum botao essencial abaixo de 44px.
- Nada essencial depende de hover.
- Sidebar nao ocupa espaco demais no iPad.
- Hero nao empurra toda a biblioteca para fora da primeira tela.
- Player e busca funcionam confortavelmente por toque.
- Desktop largo continua com experiencia completa.

## Ordem Recomendada para o Proximo Agente

1. Implementar Fase 1 em uma mudanca pequena.
2. Testar `npm run typecheck`.
3. Implementar Fase 2 e Fase 3 juntas somente se o diff continuar controlado.
4. Fazer screenshot de `768x1024` e `1024x768`.
5. Ajustar Fase 4 depois que shell/sidebar/hero estiverem estaveis.
6. So entao mexer em busca/player/paineis.

## Observacoes Importantes

- Nao reescrever o app nem trocar o design system.
- Preferir classes Tailwind e tokens CSS aos estilos inline, exceto onde ja ha
  objeto de estilo calculado como em `CategoryGrid`.
- Preservar testes existentes.
- Nao alterar logica de playback ao fazer ajustes visuais, salvo se necessario
  para controles touch.
- Electron desktop e PWA/iPad devem compartilhar o mesmo renderer.
