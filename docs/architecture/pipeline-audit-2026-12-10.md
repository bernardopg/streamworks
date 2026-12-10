# Auditoria crítica dos pipelines (2026-12-10)

Este documento guarda a linha de raciocínio da auditoria de 2026-12-10. Ela
cobriu os pipelines de canais ao vivo, VOD, metadados e addons, a
orquestração, a publicação e a entrega aos clientes. Cada defeito virou uma
tarefa do épico [AUD-00](../../.tasks/audit/AUD-00-pipeline-remediation.md),
no sprint [S00](../../.tasks/sprints/S00.md) e no milestone M13. As tarefas
trazem a evidência, a abordagem correta, os testes e o benchmark. Este
documento traz o mapa, os funis, o critério de severidade e a decisão de
arquitetura de conexão.

A auditoria foi só de leitura: código no SHA `7490c22`, dados de produção em
`/mnt/devcache/streamworks` e leitura por SSH no host de publicação. Runs de
referência:

| Pipeline | Run | Data | Duração |
|---|---|---|---|
| Daily linear | `48dc5477` | 2026-12-10 | 2h47 |
| Full validation | `2057cb55` | 2026-12-09 | 7h16 |
| VOD semanal | `38c9ec76` | 2026-12-06/07 | 6h46 |

**[M]** indica número medido em arquivo, SQLite ou log. **[I]** indica
inferência a partir do código ou dos números. Nomes de host de fontes IPTV
ficam fora do repositório público, como pede o `AGENTS.md`. As tarefas os
citam por volume ("host A, 311.952 URLs"), e o nome real fica no `TODO.md`
local.

## Conclusão

O pipeline encontra muito conteúdo e entrega pouco. A maior parte da perda
não vem de stream morto: vem de decisões do validador, como amostragem
fixa, cofre, circuit breaker e preflight HLS.

- **Filmes:** só **27%** dos filmes distintos da entrada chegam ao Cinema
  (30.929 de 113.129) [M].
- **Canais:** **34%** do pool linear nunca é testado, porque fica no cofre.
  Isso vale até para a full (80.384 URLs no daily, 84.466 na full) [M].
- **Clientes:** existem **dois catálogos**. O Hub vê 118.257 cards no
  `channel_index`. O Android vê 46.006 canais no ChannelStore, cortados por
  um orçamento de 40 MiB e com outra taxonomia [M].
- **Silêncio:** uma falha de disco em 2026-12-06 derrubou 44 publicações sem
  nenhum alerta [M].

## Mapa: da fonte ao aparelho

```text
CÁLCULO (laptop, Docker, timers systemd → laptop_job.sh)
  Canais  sources.txt + descobertas (1.751)
          → fetch (1.714 ok)
          → merge/dedup (693.064 → 270.895)
          → normalize: blocklist −39.973  ✖ AUD-23, AUD-08
          → cofre: −80.384 sem teste  ✖ AUD-02
          → preflight HLS: 3.740 reprovadas por segment 4xx  ✖ AUD-05
          → probe ffmpeg + 2ª passada (1 em 3 transitórios perdidos)  ✖ AUD-21, AUD-03
          → 135.783 URLs válidas (84% do cache de 7 dias)  ✖ AUD-22
          → channel_index: 75.035 canais com variante ok
          → snapshot current.json → post_publish (índice, país, auditoria)
  VOD     vod-merged (3,12 M) → normalize --vod-only (2,47 M URLs únicas)
          → host-prefilter: 1,53 M puladas por amostra fixa  ✖ AUD-01
          → validação HTTP: 75.560 transitórias contadas como inválidas  ✖ AUD-04
          → vod.db: 30.929 filmes em 118.137 linhas  ✖ AUD-28
          → enrich TMDB/OMDb: 61% das chaves de filme, 0 consultas de série  ✖ AUD-25
          → vod_metadata.db só local  ✖ AUD-07

PUBLICAÇÃO (publish_to_host.sh a cada 5 min)
  rsync do snapshot → ponteiro current.json (04:05)
  → channel_index.db e derivados 22 min depois  ✖ AUD-09
  → aquecimento do catálogo v2 (3–9 min; 530 s após deploy)  ✖ AUD-12
  → nenhum alerta de falha ou de frescor  ✖ AUD-10

HOST DE PUBLICAÇÃO (Phenom II X2, 11 GB) → Caddy
  Control Room: channel_index (613 MiB) + ChannelStore + chunks v2  ✖ AUD-06, AUD-18
  /api/vod/* com LIKE  ✖ AUD-31 · /api/addons/* agrega 3 addons  ✖ AUD-32

CLIENTES
  Hub Electron: API por aba, sem ETag; play direto por iptv://
  PWA: todo vídeo e logo pelo /hls-proxy do host  ✖ AUD-17
  Android: chunks v2 (~40 MiB) montados no heap; taxonomia em Kotlin  ✖ AUD-14, AUD-15, AUD-16
  Android: play direto pelo Media3 (funciona bem)
```

O mapa visual completo, com as estações e as perdas, está em
[pipeline-audit-2026-12-10.html](pipeline-audit-2026-12-10.html).

## Funis medidos

### Canais ao vivo, daily `48dc5477`

| Degrau | URLs | Perda | Causa |
|---|---|---|---|
| Fontes | 1.751 specs | 44 (2,5%) sem resposta | 24 falharam e 13 estavam em backoff |
| Entradas brutas | 693.064 | — | — |
| Após dedup | 270.895 | 422.169 duplicatas | Não é perda: é a mesma URL repetida |
| Após normalize | 230.884 | 40.011 (14,8%) | 39.973 pela blocklist (AUD-23, AUD-08) |
| Testadas | 148.437 | 82.447 | 80.384 no cofre (AUD-02), 1.779 no circuito e 284 com DRM |
| Válidas | 135.783 | 12.654 inválidas | Das frescas, 3.740 reprovaram no preflight HLS (AUD-05) |
| Publicadas | 136.603 | +820 | Histerese |
| Canais com variante ok | 75.035 de 118.257 cards | — | O funil conta URLs e não mede canais (AUD-19) |

Na full `2057cb55`, 84.466 URLs (34,2%) ficaram no cofre sem teste. Das
30.555 inválidas, 21.774 eram transitórias.

### Filmes e séries, VOD `38c9ec76`

| Degrau | Valor | Perda | Causa |
|---|---|---|---|
| Entradas VOD | 3.122.728 | — | — |
| URLs únicas | 2.474.777 | 647.951 | Duplicatas |
| Filmes distintos na entrada | 113.129 | — | Contados por script: o pipeline não mede isso (AUD-19) |
| URLs testadas | 735.131 (29,7%) | 1.526.844 pelo prefilter, 208.520 pelo breaker | AUD-01, AUD-04 |
| URLs válidas | 626.480 | 108.651 | 75.560 transitórias (AUD-04) |
| Filmes publicados | 30.929 (**27,3%**) | 82.200 | 79.814 só em hosts pulados pelo prefilter |
| Séries publicadas | 10.074 (74,6%) | 3.423 | — |
| Filmes com ficha TMDB (local) | 18.974 (61,4%) | 11.950 | 9.815 nunca consultados (AUD-25), 2.135 sem correspondência (AUD-27) |
| Fichas no host | 17.430 | 2.190 | Cache parado em 2026-11-29 (AUD-07) |

### O que o pipeline não mede

Cada um destes pontos é um defeito, porque sem ele nenhuma correção pode
ser provada (AUD-19 e AUD-20):

- Preflight aprovado por URL, como degrau do funil.
- Canais e títulos ganhos ou perdidos em cada estágio: o funil conta URLs.
- Tempo de parede de cada fase do validate (preflight, probe, 2ª passada,
  cofre e catálogo).
- Sucesso de playback de VOD.
- Descarte por host bloqueado e contribuição marginal de cada fonte.

## Critério de severidade

A severidade mede o efeito no que chega ao usuário: canais e títulos que
tocam, frescor do catálogo e desempenho do app. Ela não mede o risco técnico.

| Nível | Prioridade | Critério |
|---|---|---|
| Crítico | High | Perde dezenas de milhares de URLs ou de títulos por run, ou deixa o usuário com dados errados ou diferentes conforme o cliente. |
| Alto | High | Perde milhares de itens, atrasa o catálogo em horas, falha em silêncio ou derruba o app num aparelho suportado. |
| Médio | Medium | Perde centenas de itens, desperdiça horas de CPU ou cria divergência que ainda não mordeu. |
| Baixo | Low | Custo ou complexidade sem efeito visível no resultado. |

## Índice dos defeitos

| Tarefa | Nível | Área | Fase | Defeito |
|---|---|---|---|---|
| [AUD-01](../../.tasks/audit/AUD-01-vod-host-prefilter-sampling.md) | Crítico | VOD | 1 | Host-prefilter decide 62% do pool por amostra fixa |
| [AUD-02](../../.tasks/audit/AUD-02-vault-hides-pool.md) | Crítico | Linear | 1 | Cofre esconde um terço do pool, até na full |
| [AUD-03](../../.tasks/audit/AUD-03-breaker-skip-recorded-as-failure.md) | Crítico | Linear | 0 | Pulo do breaker gravado como falha testada |
| [AUD-04](../../.tasks/audit/AUD-04-transient-counted-invalid.md) | Crítico | VOD e linear | 1 | Transitório conta como inválido; breaker derruba host saudável |
| [AUD-05](../../.tasks/audit/AUD-05-hls-preflight-wrong-base-url.md) | Crítico | Linear | 1 | Preflight HLS resolve a URL filha contra a base errada |
| [AUD-06](../../.tasks/audit/AUD-06-two-client-catalogs.md) | Crítico | Entrega | 2 | Dois catálogos com taxonomias diferentes |
| [AUD-07](../../.tasks/audit/AUD-07-tmdb-cache-not-published.md) | Crítico | VOD | 0 | Fichas TMDB não chegam ao host |
| [AUD-08](../../.tasks/audit/AUD-08-collapse-mixes-run-kinds.md) | Alto | Linear | 0 | Colapso de host mistura runs VOD e linear |
| [AUD-09](../../.tasks/audit/AUD-09-non-atomic-publish-set.md) | Alto | Operação | 2 | Conjunto publicado não troca de uma vez |
| [AUD-10](../../.tasks/audit/AUD-10-silent-single-point-of-failure.md) | Alto | Operação | 0 | Laptop e um disco são ponto único, sem alarme |
| [AUD-11](../../.tasks/audit/AUD-11-daily-dropped-on-busy-lock.md) | Alto | Operação | 0 | Daily descartado quando o lock está ocupado |
| [AUD-12](../../.tasks/audit/AUD-12-continuous-deploy-disruption.md) | Alto | Operação | 0 | Deploy contínuo derruba o serviço a cada merge |
| [AUD-13](../../.tasks/audit/AUD-13-three-code-versions.md) | Alto | Operação | 0 | Três versões de código rodando ao mesmo tempo |
| [AUD-14](../../.tasks/audit/AUD-14-chunk-delta-illusory.md) | Alto | Entrega | 2 | Delta por chunk do catálogo v2 é ilusório |
| [AUD-15](../../.tasks/audit/AUD-15-android-catalog-in-heap.md) | Alto | Entrega | 2 | Android põe o catálogo inteiro no heap |
| [AUD-16](../../.tasks/audit/AUD-16-business-logic-triplicated.md) | Alto | Entrega | 3 | Lógica de negócio triplicada em Python, TS e Kotlin |
| [AUD-17](../../.tasks/audit/AUD-17-pwa-media-through-host.md) | Alto | Entrega | 2 | PWA passa todo vídeo e logo pelo host |
| [AUD-18](../../.tasks/audit/AUD-18-read-routes-without-http-cache.md) | Alto | Entrega | 2 | Rotas de leitura sem cache HTTP e com varredura linear |
| [AUD-19](../../.tasks/audit/AUD-19-funnel-not-measured.md) | Alto | Medição | 0 | Funil não mede canais, títulos nem fases |
| [AUD-20](../../.tasks/audit/AUD-20-reports-overwritten-divergent-counts.md) | Alto | Medição | 0 | Relatórios sobrescritos e contagens divergentes |
| [AUD-21](../../.tasks/audit/AUD-21-first-pass-loses-transients.md) | Alto | Linear | 1 | 1ª passagem perde 1 em 3 transitórios |
| [AUD-22](../../.tasks/audit/AUD-22-valid-cache-publishes-dead.md) | Médio | Linear | 1 | Cache de válido por 7 dias publica URL morta |
| [AUD-23](../../.tasks/audit/AUD-23-manual-blocks-without-ttl.md) | Médio | Linear | 1 | Bloqueios manuais permanentes e sem custo medido |
| [AUD-24](../../.tasks/audit/AUD-24-wasted-stage-time.md) | Médio | Linear | 3 | Tempo gasto à toa em merge, normalize e perfis |
| [AUD-25](../../.tasks/audit/AUD-25-enrich-never-converges.md) | Médio | VOD | 1 | Enrich não converge e deixa séries de fora |
| [AUD-26](../../.tasks/audit/AUD-26-metadata-key-without-year.md) | Médio | VOD | 1 | Chave da ficha ignora o ano |
| [AUD-27](../../.tasks/audit/AUD-27-tmdb-match-misses.md) | Médio | VOD | 1 | Casamento com o TMDB falha em títulos grandes |
| [AUD-28](../../.tasks/audit/AUD-28-vod-title-dedup.md) | Médio | VOD | 2 | Catálogo VOD sem dedup de título |
| [AUD-29](../../.tasks/audit/AUD-29-vod-cadence-coupling.md) | Médio | VOD | 3 | Cadência semanal e acoplamento ao daily |
| [AUD-30](../../.tasks/audit/AUD-30-vod-genres-fragmented.md) | Médio | VOD | 2 | Gêneros de VOD fragmentados |
| [AUD-31](../../.tasks/audit/AUD-31-vod-search-like-scan.md) | Médio | VOD | 2 | Busca VOD com LIKE em 469 MB |
| [AUD-32](../../.tasks/audit/AUD-32-addons-no-playable-gain.md) | Médio | Addons | 2 | Addons não acrescentam título tocável |
| [AUD-33](../../.tasks/audit/AUD-33-host-serves-stale-state.md) | Médio | Operação | 0 | Host serve estado velho na aba Operações |
| [AUD-34](../../.tasks/audit/AUD-34-latent-double-scheduling.md) | Médio | Operação | 0 | Agendamento em dobro latente |
| [AUD-35](../../.tasks/audit/AUD-35-sunday-backup-collision.md) | Médio | Operação | 0 | Backup de domingo colide com o VOD |
| [AUD-36](../../.tasks/audit/AUD-36-config-three-layers-two-hosts.md) | Médio | Operação | 3 | Configuração em três camadas e duas máquinas |
| [AUD-37](../../.tasks/audit/AUD-37-vod-run-cost.md) | Baixo | VOD | 3 | Custo do VOD e artefatos redundantes |
| [AUD-38](../../.tasks/audit/AUD-38-publish-polling-waste.md) | Baixo | Operação | 3 | Publicação por polling a cada 5 min |
| [AUD-39](../../.tasks/audit/AUD-39-delivery-contract-v3.md) | Crítico | Entrega | 2 | Contrato de entrega v3 (decisão abaixo) |
| [AUD-40](../../.tasks/audit/AUD-40-minimal-topology.md) | Médio | Operação | 3 | Topologia mínima: runner único e pacote por run |
| [AUD-41](../../.tasks/audit/AUD-41-country-scope-entry-filter.md) | Alto | Linear | 0 | Runs só com canais brasileiros: filtro de país por entrada (decisão do dono, 2026-12-10) |

## Decisão: como o backend se conecta ao app

### Restrições que decidem

- O catálogo muda **uma vez por dia** (daily linear) e **uma vez por
  semana** (VOD).
- O servidor é um Phenom II X2 com 11 GB. Python com GIL em 2 núcleos não
  aguenta varrer 118 mil cards a cada página de cada usuário.
- A TV de teste é uma MXQ com 1 GB e Android 7. Também estão no plano
  iPhone por sideload (M11) e Tizen (M12).
- O usuário precisa ver canal e tocar mesmo com o host fora do ar.
- O playback direto na origem já funciona no Android e no Electron, sem
  custo para o host.

### Opções comparadas

| | (a) Snapshot completo | (b) Só API REST | **(c) Híbrido** | (d) WebSocket/SSE |
|---|---|---|---|---|
| Volume | 118 mil cards e 230 mil URLs: 16 MiB gz, 127 MiB descomprimido; VOD com 518 mil episódios não cabe | Ilimitado | 75,8 mil cards funcionando com top-3 URLs: 5,1 MiB gz no aparelho; o resto e o VOD na API | Igual a (b) |
| Abertura | Instantânea | 1–3 s por aba no Phenom [I] | Instantânea | Igual a (b), mais o handshake |
| Rede por dia | ~16 MiB | Proporcional ao uso | ~5 MiB, ou um 304 de ~300 bytes | Conexão permanente |
| Host fora do ar | Navega e toca | App vazio | Navega, busca e toca | App vazio |
| Carga no host | Arquivo estático | Uma varredura por página por usuário | Arquivo estático e consultas raras | Sockets ociosos |
| MXQ 1 GB | Só gravando direto em SQLite | Boa | Boa, com SQLite e FTS4 | Ruim |
| iOS e Tizen | OK | OK | OK | O Tizen suspende sockets |
| Veredito | Rejeitado | Rejeitado | **Escolhido** | Rejeitado |

### Contrato escolhido (v3)

Os detalhes estão em [AUD-39](../../.tasks/audit/AUD-39-delivery-contract-v3.md).

1. **Snapshot gerado na máquina de cálculo**, dentro do pacote do run, e
   servido pelo Caddy como arquivo pré-comprimido. Nenhum Python fica no
   caminho.
   - O manifesto vai com `no-cache` e ETag: `run_id`, schema, abas como
     filtros, rótulos de gênero, país e qualidade, e a lista de partes.
   - A camada `cards` leva chave, nome, marca, gênero, países, qualidades,
     melhor saúde, número de variantes e id do logo. Os logos vão num
     dicionário à parte.
   - A camada `variants` leva até 3 variantes funcionando por card, com
     URL e headers.
   - O índice de títulos VOD leva filmes e séries, sem episódios (cerca de
     41 mil linhas). Este ponto é acréscimo à proposta da auditoria de
     entrega: com ele, a busca e a navegação do Cinema funcionam offline.
   - Tudo vai em 64 buckets por `hash(key) % 64`. Cada parte se chama
     `<sha256>.json.gz`, é imutável e leva `Cache-Control: immutable`.
2. **A API online**, com `ETag = run_id + hash da query`, serve só o que
   não cabe no snapshot:
   - catálogo integral, com variantes 4+ e canais descansando;
   - facetas sob pedido e detalhe do canal;
   - episódios, ficha e fontes do VOD, com busca FTS5;
   - guia e preferências.
3. **O playback vai direto na origem** em todos os clientes. Na PWA, o
   `/hls-proxy` fica só para página HTTPS com origem HTTP, ou para origem
   sem CORS. O transcode é o último recurso.
4. **Os addons são chamados direto pelo cliente**, porque o protocolo
   Stremio exige CORS. O servidor guarda a lista instalada e converte
   legendas.
5. **O Android grava o snapshot em SQLite** (FTS4, seguro na API 24), sem
   montar o catálogo no heap. As abas vêm do manifesto, então nenhum
   cliente embute taxonomia.

## Ordem de ataque

| Fase | Objetivo | Tarefas |
|---|---|---|
| 0, dias | Correções baratas que devolvem resultado e visibilidade já | AUD-41, AUD-03, AUD-07, AUD-08, AUD-10, AUD-11, AUD-12, AUD-13, AUD-19, AUD-20, AUD-33, AUD-34, AUD-35 |
| 1, volume | Recuperar canais e títulos que o validador descarta | AUD-01, AUD-02, AUD-04, AUD-05, AUD-21, AUD-22, AUD-23, AUD-25, AUD-26, AUD-27 |
| 2, entrega | Contrato v3, cache HTTP, Android em SQLite, play direto | AUD-39, AUD-06, AUD-09, AUD-14, AUD-15, AUD-17, AUD-18, AUD-28, AUD-30, AUD-31, AUD-32 |
| 3, menos peças | Simplificar a operação e tirar a lógica duplicada | AUD-16, AUD-24, AUD-29, AUD-36, AUD-37, AUD-38, AUD-40 |

AUD-19 e AUD-20 vêm primeiro dentro da fase 0, porque o benchmark das
outras tarefas sai do funil que elas criam.

## Como cada correção é provada

1. **Linha de base:** o número medido nesta auditoria, registrado na
   tarefa, com run e arquivo de origem.
2. **Teste de regressão:** com fixtures sintéticas (nada de fonte, URL ou
   dado do host real), e ele falha sem a correção.
3. **Benchmark depois:** o mesmo número no primeiro run de produção que
   rodar o código novo, lido do `funnel.json` da AUD-19, com o run citado
   na tarefa.
4. **Gates:** os do `AGENTS.md` para o que mudou, com exit code 0 visto.
5. **Registro:** um defeito achado no caminho vai para
   [BUGS.md](../../.tasks/testing/BUGS.md) e para a memória Headroom.
