---
id: ATV-05
title: "Tela inicial 10-foot: trilho de navegação, herói e fileiras"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, ui, design]
related_tasks: [ATV-03, ATV-09, UX-02, UX-04, UX-05]
last_updated: 2026-12-04
---
## Descrição

A TV usa o layout do celular esticado: o herói espreme logo e texto numa
coluna à esquerda, o carrossel troca de canal sozinho com o foco nele (OK
abre outro canal) e a grade larga deixa logos pequenos e muito vazio. Desenho
completo (trilho, overscan, escala por largura, tipografia) no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [ ] Usar os componentes e tokens do design system v2 ([UX-02](UX-02-design-system-v2.md)) na densidade `tv`; nada de componente exclusivo da TV sem motivo.
- [ ] Trilho de navegação lateral na TV (Início, Ao vivo, Filmes, Séries, Favoritos, Buscar, Configurações), recolhido em ícones e expandido com foco.
- [ ] Área segura: 48 dp nas laterais e 27 dp em cima e embaixo; fundos podem sangrar.
- [ ] Escala de medidas e tipografia derivada da largura (960 dp e 1280 dp com o mesmo enquadramento).
- [ ] Herói em layout de TV (imagem à direita, texto e ações à esquerda); auto-avanço pausado com foco e desligado no tier `LOW`.
- [ ] Fileiras horizontais (`LazyRow`) de cartões 16:9 com "agora/a seguir" quando houver EPG; cartão focado sempre inteiro na tela.
- [ ] Foco inicial no "Assistir" do herói; cada fileira lembra o último item (`focusRestorer`).
- [ ] Voltar na raiz pede confirmação ("Aperte voltar de novo para sair").
- [ ] Capturas antes/depois em 960×540 e 1280×720 dp.

## Critérios de aceite

- [ ] Do herói ao canal tocando em ≤ 5 teclas, gravado no emulador e na caixa.
- [ ] Herói parado enquanto focado; OK abre o canal mostrado.
- [ ] Nenhuma tela do celular muda (snapshots).

Andamento (2026-12-04, na ATV-03): o herói já pausa enquanto há foco dentro dele e o D-pad chega direto ao "Assistir". Falta o layout de TV e desligar o auto-avanço no tier `LOW`.
