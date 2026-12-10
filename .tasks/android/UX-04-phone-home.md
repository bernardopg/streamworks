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
last_updated: 2026-12-09
---
## Descrição

A tela inicial é a vitrine. Hoje o herói é uma faixa pequena, o mesmo canal
se repete em três lugares, o subtítulo repete o nome e o indicador de
sincronização cobre o título.

## Passos de implementação

- [ ] Herói full-bleed (~56% da altura), gradiente, título/logo, uma linha de metadados, "Assistir" e "Minha lista".
- [ ] Cabeçalho transparente sobre o herói e sólido ao rolar; sincronização como indicador discreto com prazo (ATV-07).
- [ ] Fileiras: "Continuar assistindo" com progresso, "Ao vivo agora", categorias; "Ver tudo" por fileira.
- [ ] Dedup entre herói e fileiras vizinhas; subtítulo do cartão vira o programa atual do EPG ou a categoria.
- [ ] Chips de categoria sem contagem.

## Critérios de aceite

- [ ] Nenhum canal repetido entre herói e as duas primeiras fileiras (teste do ViewModel).
- [ ] Capturas antes/depois e gravação a 60 fps sem quedas no celular.
