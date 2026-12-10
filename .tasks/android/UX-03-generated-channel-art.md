---
id: UX-03
title: "Arte gerada para canais: fundo da cor do logo e placa sem recorte"
status: To Do
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S03
tags: [android, design, images]
related_tasks: [UX-02, UX-04]
last_updated: 2026-12-09
---
## Descrição

Canal não tem pôster. Hoje o logo é recortado num quadrado dentro do cartão e
coberto por selos. Gerar um fundo consistente a partir das cores do próprio
logo, com o logo inteiro sobre uma placa, para cartões e herói.

## Passos de implementação

- [ ] Extrair cor dominante e secundária do bitmap pequeno do Coil (cálculo próprio, sem dependência nova), com cache por URL.
- [ ] Gradiente com ruído leve como fundo; logo centralizado com margem segura; monograma quando não houver logo.
- [ ] Selos (ao vivo, qualidade) num canto, fora do logo.
- [ ] Versão barata no tier `LOW` (cor sólida, sem ruído).
- [ ] Testes unitários da extração de cor (imagens sintéticas) e do cache.

## Critérios de aceite

- [ ] Nenhum logo cortado nem coberto por selo nas capturas.
- [ ] Extração não roda na thread principal; custo medido por cartão.
