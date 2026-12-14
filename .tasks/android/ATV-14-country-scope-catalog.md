---
id: ATV-14
title: "Catálogo com escopo de país no modo conectado (Brasil primeiro)"
status: Done
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S02
tags: [android, tv, catalog, memory]
related_tasks: [CAT-02, AUD-15, ATV-09]
last_updated: 2026-12-14
---
## Descrição

Na caixa de 1 GB o catálogo completo (22.275 cards, 49.399 fontes) custa
143 MB de PSS, 105 MB de heap Java e 10,5 s entre a tela inicial e o
catálogo inteiro. O mesmo app com um recorte só de cards do Brasil (1.288
cards, 1.958 fontes) fica em 50 MB de PSS, 15 MB de heap e 1,3 s (medido em
2026-12-13, release 1.24.0; tabela em
[android-benchmarks.md](../../docs/platforms/android-benchmarks.md)). A
fluidez não muda: p50 de 19–20 ms nos dois.

O servidor não tem filtro de país no `catalog-v2`. Esta tarefa entrega o
recorte por país antes da troca maior de armazenamento
([AUD-15](../audit/AUD-15-android-catalog-in-heap.md)) e da migração para o
índice único ([CAT-02](../catalog/CAT-02-android-index.md)), e deixa de
existir como caminho próprio quando a CAT-02 entrar.

## Passos de implementação

- [x] Servidor: `GET /api/catalog-v2/manifest?country=XX` gera (e guarda por run) o manifesto e os chunks só com cards que têm edição do país, com as mesmas regras de país do índice único; sem o parâmetro, nada muda. Evidência: `_catalog_v2_scoped_generation` e `published_catalog_v2_scoped` em `src/control_room_server.py`; `tests/test_catalog_v2_country.py` compara os bytes da resposta sem parâmetro com literais medidos no servidor de antes da tarefa (SHA-256 do manifesto, ETag e ids dos chunks).
- [x] ETag e cache por `(run_id, país)`; código malformado responde 400 e código bem formado sem nenhum card responde 404 `country_not_available`, sem montar nada. Evidência: até 2 recortes em memória, só do run vigente (`test_scoped_generation_is_built_once_and_bounded`, `test_run_change_during_a_build_keeps_the_newer_scope`, `test_two_threads_asking_a_new_country_build_it_once`), 304 por escopo, 400 e 404 em `tests/test_catalog_v2_country.py`.
- [x] Android: preferência "Catálogo" (Brasil, Todos os países) em Conexões, com cada opção focável pelo D-pad; padrão "Brasil" no tier `LOW` de TV e "Todos os países" nos demais. Evidência: `CatalogScopePanel`, `CatalogScopePreference` e `defaultCatalogScope`, com `CatalogScopeTest` na JVM. Implementado; a operação pelo controle (foco, OK, voltar) ainda não foi conferida na caixa.
- [x] Trocar o escopo apaga o ETag do manifesto e sincroniza de novo; o cache de chunks do escopo antigo é podado. Evidência: `scope_etagIsNeverSentForAnotherScope`, `scope_changeDropsTheStoredEtagEvenWhenTheNewSyncFails` e `scope_changePrunesTheChunksOfTheOtherScope` em `PublishedCatalogClientTest`.
- [x] Busca avisa quando o escopo esconde resultados ("Buscar em todos os países"). Evidência: `searchScopeAction` e `SearchAllCountriesAction`, logo abaixo da contagem de resultados e do estado vazio. Implementado; o foco depois do clique ainda não foi conferido na caixa.
- [x] Testes: servidor (filtro, ETag, 400, 404) e cliente (parâmetro, troca de escopo, poda, país sem canais). Evidência: `tests/test_catalog_v2_country.py`, `PublishedCatalogClientTest` (casos `scope_*`) e `CatalogScopeTest`.

## Critérios de aceite

- [x] Na caixa, escopo Brasil: PSS na tela inicial ≤ 70 MB e catálogo inteiro em ≤ 3 s depois da tela inicial, medidos pela bancada da ATV-13. 2026-12-14, com o servidor novo no host: PSS de 47,3 MB (47,1–47,4) e carga de 0,74 s, contra 138,8 MB e 10,59 s com o catálogo completo no mesmo build.
- [x] Escopo "Tudo" continua com os mesmos números de antes (sem regressão). Na caixa, 2026-12-14, release deste ramo com o catálogo completo contra a release da ATV-15: PSS 139 contra 140 MB, carga 10,6 contra 11,0 s, p50 27 e 27 ms, p90 32 contra 34 ms; o relatório da bancada não apontou regressão.
- [x] Celular sem mudança de comportamento com o padrão "Tudo". Não medido no Moto G7; nos testes da JVM o cliente com escopo vazio faz os mesmos pedidos de antes. Moto G7, 2026-12-14, build debug do `main` (`69565c0`) no pacote de desenvolvimento, sem tocar no release do dono: o padrão ficou "Todos os países" (45.550 canais, sem pedido de recorte) e o cabeçalho e a tela inicial são os de antes.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Listados no PR #169.
- [x] Merge no `main` com o `CI ok` verde. PR #169, merge `9302783`.

## Notas

- **Duas opções, não três.** A opção "Brasil e sem país" do plano saiu: dentro
  de um card brasileiro as variantes sem país já ficam no recorte, e um card só
  com fontes sem país não tem edição de país nenhum para o servidor decidir.
  A preferência guarda um código ISO (`BR`) ou vazio, então outros países cabem
  depois sem migração.
- **Regra de país.** A mesma do índice único: o card entra por qualquer edição
  do país (`country` ou `countries`). No card ficam as variantes do país, na
  ordem original, e depois as sem país; se o card não tem nenhuma das duas (o
  corte de variantes do catálogo móvel tirou a edição), vai inteiro. `primary`
  é a primeira que ficou; `country` do card vira o país pedido quando ficou
  variante dele e, se só ficaram variantes sem país, mantém o valor original;
  `countries` são os países das variantes que ficaram. Card com variante que
  não é objeto vai inteiro, como no catálogo sem recorte, que a repassa como
  veio.
- **País sem canais.** O servidor anota os países com card ao montar a geração
  completa. Código bem formado fora dessa lista responde 404
  `country_not_available` sem montar nem guardar nada. No app, só esse 404 (e
  não qualquer 404, que continua valendo "servidor sem v2") leva a um pedido
  do manifesto sem país, uma vez; a abertura seguinte faz os dois pedidos
  pequenos e termina em 304.
- **O que está em uso.** A opção marca "Em uso" pelo escopo gravado no snapshot
  da tela, não pela escolha. Com os dois diferentes, uma linha fixa diz qual
  catálogo está em uso e o motivo quando o app sabe (servidor sem recorte,
  país sem canais, última atualização com falha). Ao reabrir sem rede o motivo
  não é conhecido e a linha só diz o que está na tela. Escolher de novo a
  mesma opção nesse estado sincroniza outra vez.
- **Padrão por aparelho.** Enquanto a pessoa não escolhe, o padrão é decidido a
  cada abertura do app (`isTelevision` e o tier de `resolveDeviceProfile`). O
  perfil que a interface resolve na abertura nasce na composição, depois do
  `CatalogViewModel`, então não dá para reaproveitá-lo sem mudar a ordem de
  criação; fica como está.
- **Endereço dos chunks.** O escopo vai no id (`BR.<hash>`), depois do run, e
  não em query string: a checagem de origem do app
  (`/api/catalog-v2/chunks/<run_id>/`) continua valendo sem mudança.
- **Servidor novo, app antigo.** Sem `?country=` a resposta é byte a byte a de
  antes (manifesto, ids de chunk e ETag), então o app antigo não percebe nada.
- **App novo, servidor antigo.** O servidor ignora o parâmetro e manda o
  manifesto sem `country`. O app aceita como catálogo completo, não repete o
  pedido e mostra em "Catálogo" que o catálogo completo está em uso. Manifesto
  de outro país, ou com recorte que ninguém pediu, é recusado.
- **ETag no app.** O arquivo `catalog-v2-manifest.etag` passa a ter quatro
  linhas com recorte (ETag, run, escopo pedido, escopo entregue) e continua com
  duas sem recorte; arquivo de duas linhas vale como "todos os países". O
  `If-None-Match` só vai quando o escopo pedido é o do arquivo e o catálogo em
  memória é o do run e do escopo entregue.
- **Memória no servidor.** O recorte é montado a partir da geração completa já
  em memória (relê os chunks um a um, sem remontar o snapshot v1) e fica
  guardado por `(run, país)`, no máximo dois, só do run vigente; o terceiro
  país tira o menos usado recentemente, e o pedido de um chunk desse recorte o
  monta de novo. O primeiro pedido de um país espera a montagem na mesma trava
  da geração completa. Se o run troca durante a montagem, o recorte antigo não
  entra no cache nem tira o do run novo.
- **Limite conhecido.** O recorte herda o corte da prateleira "todos" do
  catálogo móvel: canal brasileiro que ficou fora do catálogo inteiro por
  orçamento também não entra no recorte. Montar o recorte antes do corte fica
  para a CAT-02.
- **Falta na caixa.** PSS e tempo de carga com o recorte, pela bancada da
  ATV-13; a navegação da opção "Catálogo" pelo controle (foco, OK, voltar); e
  "Buscar em todos os países": alcance pelo controle e o foco indo para o
  primeiro resultado ou para o teclado depois do clique.

2026-12-14, na caixa, antes do merge (o servidor de produção ainda não tem o
recorte, então o que se pôde conferir é o caminho de servidor antigo):

- primeira abertura do build novo: o app pediu `country=BR` (padrão da TV de
  1 GB), o servidor ignorou, o catálogo inteiro foi aceito uma vez (evento
  `country_scope_ignored`, motivo `SERVER_WITHOUT_SCOPE`) e o arquivo do ETag
  passou a ter quatro linhas; a segunda abertura foi um 304 em 0,35 s, sem
  regravar `catalog.json`; nenhum crash;
- "Catálogo" pelo controle: menu, "Dispositivo e servidor", e sete teclas
  para baixo chegam às opções; a opção focada tem contorno branco; "Em uso"
  marcou "Todos os países" e "Escolhida" marcou "Brasil", que é o que estava
  na tela; OK troca a opção e mostra "Atualizando o catálogo: n de N"; voltar
  fecha a tela;
- visto e fora do escopo: "Dispositivo e servidor" fica a 20 teclas do topo
  do menu, e os botões da tela Conexões quase não mostram o foco
  ([ATV-11](ATV-11-search-settings-dpad.md)).

Falta, depois do merge e da implantação no host: medir o recorte do Brasil
na caixa (PSS e carga) e a ação "Buscar em todos os países" pelo controle.

2026-12-14, depois do merge e da implantação no host: a caixa recebeu o
recorte (2.454 canais), `catalog-v2-chunks` foi de 42 MB para 2,3 MB e os
dados do app de 79 MB para 4,7 MB. A primeira abertura de um run novo
sincroniza em cerca de 12 s; as seguintes são um 304 em 0,7 s. Relatório em
[android-benchmarks.md](../../docs/platforms/android-benchmarks.md).

Defeito visto na caixa: uma abertura logo depois da publicação de um run
falhou com `SocketTimeoutException` (o app espera 12 s por leitura; o
servidor monta a geração completa e depois o recorte no primeiro pedido). O
catálogo anterior ficou na tela e a abertura seguinte funcionou. Correção
sugerida: o servidor montar o recorte do Brasil junto com a geração, na
publicação ([CAT-06](../catalog/CAT-06-index-memory.md)).

Corrigido em 2026-12-14 no servidor: uma ronda a cada 30 s remonta a geração
v2 e os recortes dos países já pedidos depois de cada run novo
(`warm_catalog_v2`; registro em [BUGS](../testing/BUGS.md)).

Fica aberto: o critério do celular (Moto G7 não medido) e a ação "Buscar em
todos os países" pelo controle, que entra no roteiro da caixa da
[ATV-16](ATV-16-tv-home-defects.md).
