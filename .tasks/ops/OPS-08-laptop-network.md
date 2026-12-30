---
id: OPS-08
title: "Jobs do notebook esperam a rede e não gastam o plano do celular"
status: Done
assignee: bernardopg
parent: OPS-00
priority: High
milestone: M10
sprint: S11
tags: [ops, pipeline, rede, resiliencia]
related_tasks: [OPS-01, AUD-13]
last_updated: 2026-12-29
---
## Descrição

A máquina de cálculo é um notebook. Em 2026-12-29 ela ligou depois de 34 horas
desligada: os timers atrasados dispararam no boot, antes de o Wi-Fi conectar, o
daily falhou em menos de 1 minuto e o guia indexou 0 canais (63 guias com
`URLError`). O systemd não repete um `Persistent=true` que já disparou, então o
dia ficou sem run.

No mesmo dia a máquina estava no ponto de acesso de um celular. O daily das
04:00 e o full do meio-dia baixariam as listas e testariam os canais pelo plano
de dados. E a publicação usa o alias da LAN: fora de casa todo batimento falhava
depois de mais de 1 minuto de tentativas, embora o host respondesse pela
tailnet.

## Passos de implementação

- [x] `tools/ci/network_gate.py`: espera a rede (DNS e TCP) por até 3 minutos e
      adia o job que depende dela quando não há internet ou a conexão é limitada.
- [x] `laptop_job.sh` chama o porteiro antes de reconstruir a imagem; adiado não
      é falha da unit. O batimento retoma os adiados.
- [x] `publish_to_host.sh` aceita `STREAMWORKS_PUBLISH_HOST_FALLBACK`, com o
      recibo preso ao host e não ao caminho.
- [x] Definir o caminho alternativo no `.env` da máquina de cálculo (2026-12-29).

## Critérios de aceite

- [x] Teste: conexão limitada ou sem internet adia; com rede livre o batimento
      dispara o job uma vez e a anotação some quando ele passa
      (`tests/test_network_gate.py`).
- [x] Teste: porteiro quebrado não impede o job.
- [x] Teste: sem resposta na LAN a publicação segue pelo outro alias e não
      republica o que já foi (`tests/test_deploy_host.py`).
- [x] Teste: quando nenhum caminho responde, o batimento tenta cada um uma vez,
      registra uma mensagem e termina com erro, sem gravar o recibo.
- [x] Na máquina de cálculo: um job adiado no celular e retomado fora dele, com o
      registro do systemd citado aqui (Notas, 2026-12-29, 19:30).
- [x] Merge no `main` com o `CI ok` verde (#333, `dbe14a68`, 2026-12-29).

## Notas

- O NetworkManager respondeu `no (guessed)` no ponto de acesso do iPhone, por
  isso o gateway fixo dele entra na regra.
- Runs pedidos no Hub ou no bot não passam pelo porteiro: foram pedidos por uma
  pessoa.
- 2026-12-29, na máquina de cálculo, fora de casa: o batimento das 17:18 achou o
  alias da LAN sem resposta, publicou pelo caminho alternativo e atualizou o
  servidor para `b9527c37` às 17:22:53 (4 min 41 s, com a troca da imagem). Os
  batimentos anteriores do dia falhavam. Falta o job adiado e retomado em casa.
- 2026-12-29, 17:33: a internet do celular caiu durante o batimento, e cada passo
  esperou os seus 10 s até o erro. Agora ele para na primeira conferência; o das
  17:48 já tinha publicado sozinho.
- 2026-12-29, 19:30, prova do adiamento e da retomada. A máquina saiu do ponto
  de acesso do celular para um Wi-Fi comum entre 19:48 e 20:04:

  ```text
  19:30:01 laptop_job.sh: job guide adiado: conexão limitada
  19:30:01 systemd: Finished StreamWorks: job guide do pipeline.
  20:04:19 laptop_job.sh: rede de volta: retomando guide
  20:07:52 laptop_job.sh: guia: 1712 canais indexados em 205s; 6 guias com erro
  20:08:31 systemd: Finished StreamWorks: job guide do pipeline.
  ```

  O adiamento não marcou a unit como falha, e a anotação sumiu no fim.
