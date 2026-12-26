---
id: UX-03
title: "Arte gerada para canais: fundo da cor do logo e placa sem recorte"
status: Done
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S03
tags: [android, design, images]
related_tasks: [UX-02, UX-04]
last_updated: 2026-12-26
---
## Descrição

Canal não tem pôster. Hoje o logo é recortado num quadrado dentro do cartão e
coberto por selos. Gerar um fundo consistente a partir das cores do próprio
logo, com o logo inteiro sobre uma placa, para cartões e herói.

## Passos de implementação

- [x] Extrair cor dominante e secundária do bitmap pequeno do Coil (cálculo próprio, sem dependência nova), com cache por URL.
- [x] Gradiente com ruído leve como fundo; logo centralizado com margem segura; monograma quando não houver logo.
- [x] Selos (ao vivo, qualidade) num canto, fora do logo.
- [x] Versão barata no tier `LOW` (cor sólida, sem ruído).
- [x] Testes unitários da extração de cor (imagens sintéticas) e do cache.

## Critérios de aceite

- [x] Nenhum logo cortado nem coberto por selo nas capturas.
- [x] Extração não roda na thread principal; custo medido por cartão.

## Notas

- 2026-12-26: a primeira versão punha uma placa cinza atrás de todo logo e deixava o selo de qualidade ilegível sobre fundo claro; as capturas em emulador de TV (API 24) e de celular mostraram os dois. Agora só o logo recortado de tinta escura ganha fundo claro. O país desceu para a faixa dos selos, porque na linha do nome cortava o nome do canal. A extração roda em `Dispatchers.Default`; falta medir o custo por cartão na caixa.

- 2026-12-26, caixa de referência, 60 logos de 256 px: 2,5 ms por logo novo (p90 de 3,7–4,3 ms) e 0,1 ms em cache, em `Dispatchers.Default`. Medido por `LogoPaletteCostTest` no APK de teste, sem AOT; no release deve custar menos.
