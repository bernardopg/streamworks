# Identidade visual e media kit

Tudo o que representa o StreamWorks fora do código: símbolo, nome, cores,
tipografia e as peças prontas para divulgar o projeto. Os arquivos ficam em
[`assets/brand/`](../../assets/brand/) e saem de um único gerador; o pipeline
dos ícones de cada plataforma está em [Ícones](icons.md).

## Peças

| Peça | Arquivo | Quando usar |
| --- | --- | --- |
| Ícone do app | [`streamworks-icon.svg`](../../assets/brand/streamworks-icon.svg) | Lojas, lançadores, avatar do projeto |
| Ícone pequeno | [`streamworks-icon-small.svg`](../../assets/brand/streamworks-icon-small.svg) | 16 a 24 px (favicon, barra de tarefas) |
| Ícone até a borda | [`streamworks-icon-bleed.svg`](../../assets/brand/streamworks-icon-bleed.svg) | Plataformas que aplicam a própria máscara (iOS, PWA maskable) |
| Símbolo | [`streamworks-mark.svg`](../../assets/brand/streamworks-mark.svg) | Sobre fundo escuro, sem o tile |
| Símbolo em uma cor | [`streamworks-mark-mono.svg`](../../assets/brand/streamworks-mark-mono.svg) | Impressão, marca d'água, uma tinta (`currentColor`) |
| Logo horizontal | [`streamworks-logo-dark.svg`](../../assets/brand/streamworks-logo-dark.svg) · [`-light.svg`](../../assets/brand/streamworks-logo-light.svg) | Cabeçalhos; `dark` tem o nome claro, para fundo escuro |
| Banner do README | [`png/readme-banner.png`](../../assets/brand/png/readme-banner.png) | Topo de páginas e apresentações (1600×520) |
| Imagem de compartilhamento | [`png/social-preview.png`](../../assets/brand/png/social-preview.png) | Open Graph e *social preview* do GitHub (1280×640) |

Os PNGs em `assets/brand/png/` são exportações dos SVGs. O banner e a imagem
de compartilhamento têm texto em Inter, por isso a versão a usar é o PNG: um
SVG exibido como imagem não carrega a fonte.

A imagem de compartilhamento do repositório é enviada à mão em *Settings →
General → Social preview*; a API do GitHub não tem esse campo.

## Símbolo

Dois arcos de sinal no topo, trilhos que convergem num losango com play e um
arco inferior: fontes que entram, um ponto que valida e o que segue para o
player. O traçado é o mesmo em todas as plataformas, num canvas quadrado.

- **Proporção:** o ícone é sempre quadrado. O tile ocupa 87,5% do canvas, com
  margem de 6,25% de cada lado e raio de 22% do lado.
- **Área de respiro:** deixe livre, em volta do logo, pelo menos a altura do
  losango.
- **Tamanho mínimo:** o símbolo completo a partir de 32 px. Abaixo disso, use
  o ícone pequeno.
- **Não faça:** esticar, girar, trocar as cores, aplicar sombra ou contorno, ou
  pôr o símbolo colorido sobre fundo claro (use o de uma cor).

## Cores

| Cor | Hex | Uso |
| --- | --- | --- |
| Fundo | `#07070D` | Fundo do ícone, das telas e das peças |
| Violeta | `#A855F7` | Moldura, arco interno e trilhos de baixo |
| Ciano | `#22D3EE` | Fim do degradê da moldura |
| Verde sinal | `#55F36A` | Arco externo, trilhos de cima e play |
| Verde-água | `#2DD4BF` | Fim do degradê do arco inferior |
| Texto claro | `#F4F2FF` | Nome sobre fundo escuro |
| Texto escuro | `#12101F` | Nome sobre fundo claro |

A interface usa um violeta de ação um pouco mais fechado (`#7C3AED`) e os
estados `#34D399` (ok), `#FBBF24` (atenção) e `#FB7185` (erro). Os tokens da
UI estão em
[`assets/Streamworks Design System/`](../../assets/Streamworks%20Design%20System/README.md).

## Tipografia

| Papel | Fonte | Licença |
| --- | --- | --- |
| Nome e títulos | Chivo (700–800) | SIL Open Font License 1.1 |
| Texto | Inter (400–600) | SIL Open Font License 1.1 |
| Código, IDs e versões | JetBrains Mono | SIL Open Font License 1.1 |

O nome "StreamWorks" no logo é Chivo ExtraBold convertido em contornos
(`assets/brand/wordmark.json`), então o SVG não depende de fonte instalada.
Escreva sempre **StreamWorks**, com S e W maiúsculos e sem espaço.

## Regenerar

```bash
python tools/brand/build_brand.py     # SVGs da marca
tools/generate_brand_assets.sh        # PNGs de todas as plataformas
```

Para mudar o texto do nome é preciso a fonte e o `fonttools`:

```bash
uv run --with fonttools python tools/brand/build_brand.py --font 'Chivo[wght].ttf'
```

Nunca edite um PNG gerado: altere `tools/brand/build_brand.py` (ou o SVG do
Android) e rode os scripts.

## Uso por terceiros

O código é MIT. O nome e o símbolo identificam este projeto: use-os para se
referir ao StreamWorks (artigos, tutoriais, pacotes da comunidade), sem sugerir
que um fork ou serviço é o projeto oficial.
