---
id: UX-04
title: "Tela inicial do celular: herói cinematográfico e fileiras sem repetição"
status: To Do
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S04
tags: [android, design, home]
related_tasks: [UX-02, UX-03, ATV-05]
last_updated: 2026-12-27
---
## Descrição

A tela inicial é a vitrine. Hoje o herói é uma faixa pequena, o mesmo canal
se repete em três lugares, o subtítulo repete o nome e o indicador de
sincronização cobre o título.

## Passos de implementação

- [x] Herói full-bleed (~56% da altura), gradiente, título/logo, uma linha de metadados, "Assistir" e "Minha lista".
- [x] Cabeçalho transparente sobre o herói e sólido ao rolar; sincronização como indicador discreto com prazo (ATV-07).
- [x] Fileiras: "Continuar assistindo" com progresso, "Ao vivo agora", categorias; "Ver tudo" por fileira.
- [x] Dedup entre herói e fileiras vizinhas; subtítulo do cartão vira o programa atual do EPG ou a categoria.
- [x] Chips de categoria sem contagem.

## Critérios de aceite

- [x] Nenhum canal repetido entre herói e as duas primeiras fileiras (`PhoneHomeTest`).
- [ ] Capturas antes/depois e gravação a 60 fps sem quedas no celular.

## Notas

- 2026-12-27: a escolha dos destaques e a deduplicação ficam em `phoneHome`,
  função pura. "Continuar assistindo" e "Favoritos" são escolhas da pessoa, então
  quem cede o canal é o destaque; com um canal só no catálogo, ele pode repetir.
  Sem guia no servidor, "No ar agora" some.
- O herói antigo de toque e o `HeroCompact` foram removidos. A TV não mudou.
- Testes no emulador: 19 no celular (API 37) e 25 na TV (API 24). A gravação no
  emulador, em debug, ficou entre 15 e 26 fps e não vale como medida: os 60 fps
  dependem de build release em aparelho físico.
