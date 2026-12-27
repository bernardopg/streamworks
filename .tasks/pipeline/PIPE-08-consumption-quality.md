---
id: PIPE-08
title: "Qualidade de consumo: startup, logos, EPG e VOD"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: Low
milestone: M5
sprint: S09
tags: [pipeline, quality, epg, logos]
related_tasks: [ATV-08, AUD-19, AUD-32]
last_updated: 2026-12-27
---
## Descrição

Aprovado pela validação não quer dizer bom de assistir: latência ausente em
parte dos aprovados, logos em ~54% dos publicados e feeds de EPG no teto de
tamanho. Medir o que o usuário sente, separado do probe.

## Passos de implementação

- [x] Startup, buffering e fallback medidos no Hub e no Android, separados do probe.
- [x] Logos: fontes confiáveis por canal, cache negativo com TTL, cobertura por fonte.
- [x] EPG: cobertura por canal e por horário; `tvg-id` ambíguo.
- [x] VOD: métricas separadas do linear.

## Critérios de aceite

- [x] Métricas com denominador explícito e testes de identidade/fallback.

## Notas

- 2026-12-27: a seção `consumo` do funil (`src/run_consumption.py`, em
  `docs/operations/docker-local.md`) mede logos, guia e VOD, cada taxa com o
  denominador ao lado. Identidade: `tvg-id` inventado pelo normalize não conta
  como id, e o mesmo id em dois canais é ambíguo. Reserva: canais e filmes com
  mais de uma fonte.
- Linha de base do daily `aa2266cb` (27/12), com o guia de 0,2 h:

  | Medida | Valor | Denominador |
  |---|---|---|
  | Canais com logo | 84,65% | 5.668 canais com variante `ok` |
  | Streams com logo acessível | 70,14% | 11.110 publicados |
  | Canais com reserva | 24,38% | 5.668 |
  | Canais de TV com `tvg-id` da fonte | 50,16% | 3.862 (sem 1.806 rádios) |
  | Canais de TV com `tvg-id` ambíguo | 14,81% | 3.862 (205 ids) |
  | Canais de TV com programa no ar agora | 25,63% | 3.862 |
  | O mesmo daqui a 12 h | 25,09% | 3.862 |

  VOD do run `7b85ae41`: 98,07% dos 28.850 filmes com capa, 88,97% com ficha
  e 86,07% com reserva; 94,81% das 9.827 séries com capa.
- A perda do guia é de identidade, não de horário: a cobertura quase não cai
  em 12 h, e metade dos canais de TV não traz `tvg-id` da fonte.
- 2026-12-27, guia pelo nome: `hub_guide.py build` dá apelido no guia ao
  `tvg-id` que nenhum XMLTV conhece, pelo nome e país do canal. O id não muda,
  porque é a identidade do canal nas preferências. Medido com a playlist do
  `aa2266cb` e os 59 guias baixados às 07:49: de 1.000 para 1.039 canais de TV
  com programação (25,89% para 26,90%), nenhum perdido, os 39 conferidos um a
  um. Canal numerado ("Globo RJ 2") e id usado por canais diferentes ficam sem
  guia de propósito. O teto é baixo: 2.500 canais de TV não têm par em nenhum
  XMLTV, em boa parte canais 24h de um título só.
- 2026-12-27, travadas e trocas de fonte: os clientes relatam um evento `ended`
  por sessão e o funil ganha `playback.sessoes` (regras em
  `docs/catalog-auth-v2.md`). Conferido no emulador com quedas reais de HLS e
  MPEG-TS contra a origem sintética (`LiveRecoveryDeviceTest`). A primeira
  leitura de produção depende do Hub publicado e do app atualizado.
