---
id: AUD-53
title: "Aquecimento do catálogo v2 leva 100 s com montagem de 4 s"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, médio, control-room, catalogo-v2]
related_tasks: [AUD-14, AUD-18, AUD-54]
last_updated: 2026-12-28
---
## Descrição

**Nível: Médio.** Depois de publicar um run, o `publish_to_host.sh` aquece o catálogo v2 completo com um pedido ao manifesto. O pedido levou 101,8 s, mas a montagem no control-room levou 4,4 s. Uns 97 s acontecem fora da montagem medida.

A medida da montagem começa depois de pegar o `_v2_build_lock` (`published_catalog_v2` em `src/control_room_server.py`), então espera por esse lock não entra nela. Candidatos, ainda não medidos:

- espera pelo `_v2_build_lock` ou pelo `_lock` enquanto outra montagem roda (ronda, recorte por país, índice);
- carga do snapshot novo antes da montagem, fora do trecho medido;
- serialização e envio do manifesto para o cliente.

### Evidência

- Daily manual de 2026-12-15 (run `c208589e`): `catálogo v2 aquecido: HTTP 200 em 101.845107s` no aquecimento da publicação; o log do control-room tem `v2 montado pelo pedido: run c208589e, escopo completo, 4387 ms` [M].
- Daily de 2026-12-15 04:45 (run `909aa9a5`): aquecimento em 91,6 s, antes de existir o log das montagens [M].
- Implantação de 2026-12-15 13:42, processo recém-iniciado e mesmo run: aquecimento em 8,1 s com montagem de 656 ms [M].

### Impacto

O primeiro aparelho que pede o v2 logo depois da publicação espera ou estoura o tempo. O aquecimento segura o job de publicação por quase 2 minutos.

### Abordagem correta

Medir antes de mudar: registrar no log do control-room a espera pelos locks, a carga do snapshot, a montagem e a serialização de cada pedido de manifesto. Só então atacar a fase que domina.

## Passos de implementação

- [x] Linha de log por pedido de manifesto com espera de lock, carga do snapshot, montagem e serialização, em ms.
- [x] Medir uma publicação real com o log novo e registrar aqui a fase que domina.
- [x] Corrigir a fase dominante e medir de novo no mesmo método.

## Critérios de aceite

### Testes

- [x] Teste: a linha de log separa as fases com tempos controlados (`time.perf_counter` simulado).
- [x] Teste de regressão para a correção da fase dominante (`tests/test_catalog_v2_restart.py`, `tests/test_deploy_host.py`).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Aquecimento do v2 depois de publicar | 101,8 s (run `c208589e`) | ≤ 15 s | linha `catálogo v2 aquecido` do job de publicação |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-15: achado na medição da ronda do v2 ([android-benchmarks.md](../../docs/platforms/android-benchmarks.md), "Primeira sincronização depois de uma publicação").
- 2026-12-26: o log separa trava, snapshot, montagem e serialização de cada
  manifesto fora do cache. A leitura do código não provou de onde vêm os 97 s;
  a fase dominante sai da próxima publicação com esta versão no servidor.

- 2026-12-26, publicação do run `271da673` (05:00): `locks 15239 ms, snapshot
  57 ms, montagem 22890 ms, serialização 0 ms`, 38 s no total contra os 101,8 s
  da linha de base. Domina a montagem do recorte completo, que leva 22 a 26 s
  no host de publicação e 8 s na máquina de cálculo. A espera de 15 s é a mesma
  montagem, feita pela ronda para o run anterior logo antes da troca.
- O catálogo v3 já sai montado da máquina de cálculo. A meta de 15 s só importa
  para aparelhos com app anterior ao v3, então a correção pode ser aposentar o
  v2 quando eles atualizarem.

- 2026-12-27, publicação do run `aa2266cb`: `locks 17401 ms, montagem 0 ms`.
  O pedido de aquecimento só esperava a montagem que a ronda já fazia
  (26,6 s). Pior: ele contava como demanda de aparelho, então o v2 era refeito
  a cada run para sempre. A publicação e o deploy deixam de pedir o v2, e a
  ronda só o monta se um aparelho o pediu nos últimos 30 dias.
- No mesmo código: pedido v3 de um país não renovava a demanda, e o recorte
  sairia do pacote 7 dias depois do último pedido v2. Agora renova.
- A sonda "Testar conexão" do app (`ServerReachability`) pedia o manifesto v2 e
  desistia em 6 s, antes de a montagem acabar. Agora pede o v3 e só cai no v2
  com 404.
- Falta medir uma publicação com esta versão.
- 2026-12-27, em produção no `1854fe58` (#271): o deploy das 07:03 terminou sem
  esperar o v2; no das 06:48, com o código anterior, essa espera foi de 17,6 s.
  A ronda montou o v2 em segundo plano em 27,5 s, porque ainda há demanda
  registrada. Falta conferir a publicação de um run novo (daily de 28/12).

- 2026-12-28, publicação do run novo `06afad3f`: 39 s do começo ao fim (04:10:08
  a 04:10:47), sem a espera do v2. A etapa que levava 101,8 s deixou de existir
  no caminho da publicação.
