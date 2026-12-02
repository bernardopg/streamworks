# StreamWorks Design System

Identidade dark/neon compartilhada pelo Hub, PWA, Android e relatórios. O
master oficial do ícone é
[`../brand/streamworks-icon.svg`](../brand/streamworks-icon.svg); assets
derivados são gerados por `tools/brand/build_brand.py` e
`tools/generate_brand_assets.sh` e não devem ser editados à mão. O media kit
está em [`docs/reference/brand.md`](../../docs/reference/brand.md).

## Superfícies

| Superfície | Implementação | Papel |
| --- | --- | --- |
| StreamWorks Hub | `apps/hub/` | launcher, player e operações |
| Android/TV | `apps/android/` | experiência nativa touch/remote |
| Relatório | `src/reporting/dashboard/` | saída HTML estática do pipeline |

Hub desktop e PWA são o mesmo renderer React. O relatório é um artefato
operacional, não uma aplicação concorrente.

## Fundamentos

- Fundo: `#07070D`.
- Ação primária: violeta `#7C3AED` / suave `#A78BFA`.
- Sucesso/sinal: esmeralda `#34D399`.
- Erro: rose `#FB7185`.
- Tipografia: Inter/system UI; mono somente para IDs, versões e comandos.
- Formas: cantos 12–24 px, borda branca sutil e glass apenas em superfícies
  elevadas.
- Movimento: 120–220 ms; respeitar `prefers-reduced-motion`.

## Marca e ícones

- Preserve transparência, proporção e área segura do master.
- Não adicione estrelas, selos ou texto ao símbolo.
- Favicons e tray usam variantes próprias, legíveis entre 16 e 64 px.
- Adaptive/maskable icons mantêm o motivo dentro da safe zone.
- Ícones funcionais usam Lucide no Hub e Material/Compose no Android.

## Conteúdo

Texto em pt-BR, direto e curto. Use sentence case, verbos de ação e nomes
consistentes: **StreamWorks Hub**, **Web & iOS**, **Android & TV** e
**Operações & CLI**.

## Referências

- `colors_and_type.css`: tokens e exemplos CSS.
- `preview/`: cartões de inspeção visual.
- `ui_kits/streamworks-hub/`: referência do Hub.
- `ui_kits/streamworks-report/`: referência do relatório.
