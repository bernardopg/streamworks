---
id: ATV-11
title: "Busca, conexão com o servidor e configurações com o D-pad"
status: In Progress
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S03
tags: [android, tv, ui]
related_tasks: [ATV-03, ATV-10]
last_updated: 2026-12-26
---
## Descrição

Busca, "Conectar servidor", diagnóstico e ajustes foram feitos para toque.
Na TV, campos de texto precisam abrir o teclado do sistema pelo D-pad, listas
precisam de foco previsível e não pode haver alvo pequeno sem foco.

## Passos de implementação

- [ ] Busca: campo focável abre o teclado do sistema; resultados em fileiras; voz só quando `RecognizerIntent` existir. Mudou em 2026-12-06: na TV a busca do catálogo e a do Cinema usam o teclado do próprio app (`TvKeyboard`), porque o teclado do sistema da caixa não se navega pelo D-pad. Falta conferir num aparelho; voz não foi feita.
- [x] "Conectar servidor": URL e token digitáveis pelo controle, com colar via celular fora do escopo.
- [x] Configurações e diagnóstico navegáveis em lista, com foco inicial e voltar hierárquico.
- [x] Auditoria de alvos sem foco (ícones sem `clickable`/`focusable`).

## Critérios de aceite

- [ ] Buscar um canal, conectar um servidor e mudar um ajuste só com o controle no emulador TV.
- [x] Nenhum elemento acionável sem foco visível.

Andamento (2026-12-05): a tela "Conexões" passou a receber o foco ao abrir
e a prender o D-pad, com contorno de foco nos campos e botões. Com isso, a
caixa MXQ foi configurada só com o controle. Falta sair de um campo de texto
com a seta para baixo, que hoje exige voltar mais TAB, além da busca e do
diagnóstico. Detalhes em [BUGS.md](../testing/BUGS.md).

Andamento (2026-12-06): na caixa MXQ a busca abria o teclado de toque
(LatinIME, o único instalado além do Pinyin) e o D-pad não digitava nem saía
do campo. Registrado em [BUGS.md](../testing/BUGS.md). O `TvKeyboard` tem
também o layout completo (maiúsculas e símbolos) para o endereço e o token
de "Conexões", que ainda usam o campo do sistema. A instalação por QR e
código (ADD-05) é o caminho para não digitar token no controle.
- 2026-12-14: revisão do Cinema na caixa pelo controle. Corrigidos o foco ao
  sair de uma série e ao fechar a ficha, a ficha de título indisponível sem
  foco, a paginação com repetidos, a temporada indicada pelo servidor e o
  nome do episódio; a busca com o teclado do app foi conferida na caixa
  (digitar, filtrar e voltar). Registro em
  [BUGS](../testing/BUGS.md) e medição em
  [android-benchmarks.md](../../docs/platforms/android-benchmarks.md). A busca
  por voz continua por fazer.
- 2026-12-14: corrigidos também o total da busca, o nome da série repetido no
  episódio e o botão "Cinema" do painel de conexões, que abria o navegador.
- 2026-12-15: conferência com a 1.25.0 publicada. Na caixa, com o APK da
  release, as abas Programas (vazia no servidor) e Addons (447 títulos, ficha,
  volta e reprodução de um título); no Moto G7, os 33 testes instrumentados e
  o botão "Cinema" do painel de conexões. Detalhe em
  [android-benchmarks.md](../../docs/platforms/android-benchmarks.md).
- 2026-12-15: segunda passada na caixa com a 1.25.0 publicada: segunda página
  da grade do Cinema e o botão em "Buscando streams…" com o foco. Visto e fica:
  o mesmo filme em vários cards quando o título varia, e pôster sem capa que
  aparece vazio em vez de mostrar a inicial.
- 2026-12-15: corrigidos o filme repetido em vários cards, a capa que não
  carrega e o foco que saía da tela ao segurar a seta na grade do Cinema.
- 2026-12-15: a mensagem do Cinema para HTTP 502, 503 e 504 diz que o
  servidor está reiniciando e pede nova tentativa.

## Notas

- 2026-12-26, emulador API 24: endereço e token são digitados no teclado do
  app, com o token mascarado; "Conexões" virou lista com foco inicial, e o
  voltar fecha uma camada por vez. `TvActionAuditTest` reprova ação sem
  contorno de foco; achou oito, já corrigidas. Falta repetir na caixa. Busca por
  voz continua fora.
