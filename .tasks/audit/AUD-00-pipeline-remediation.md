---
id: AUD-00
title: "Épico: saneamento dos pipelines (auditoria de 2026-12-10)"
status: To Do
assignee: bernardopg
priority: High
milestone: M13
sprint: S00
tags: [epic, audit, pipeline, delivery, ops]
related_tasks: [PIPE-00, CAT-00, OPS-00]
last_updated: 2026-12-10
---
## Descrição

A auditoria crítica de 2026-12-10 mostrou que o pipeline encontra muito
conteúdo e entrega pouco: 27% dos filmes distintos chegam ao Cinema, 34%
do pool linear nunca é testado e os clientes veem dois catálogos
diferentes. Cada defeito virou uma tarefa filha com nível, evidência,
abordagem correta, testes e benchmark. O raciocínio, o mapa, os funis e a
decisão de conexão estão em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).

## Passos de implementação

- [x] [AUD-01](AUD-01-vod-host-prefilter-sampling.md): Host-prefilter do VOD decide 62% do pool por amostra fixa
- [x] [AUD-02](AUD-02-vault-hides-pool.md): Cofre esconde um terço do pool linear, até na full
- [x] [AUD-03](AUD-03-breaker-skip-recorded-as-failure.md): Pulo do circuit breaker gravado como falha testada
- [x] [AUD-04](AUD-04-transient-counted-invalid.md): Transitório conta como inválido e o breaker derruba host saudável
- [x] [AUD-05](AUD-05-hls-preflight-wrong-base-url.md): Preflight HLS resolve a URL filha contra a base errada
- [ ] [AUD-06](AUD-06-two-client-catalogs.md): Dois catálogos com taxonomias diferentes nos clientes
- [x] [AUD-07](AUD-07-tmdb-cache-not-published.md): Fichas TMDB não chegam ao host de publicação
- [x] [AUD-08](AUD-08-collapse-mixes-run-kinds.md): Colapso de host mistura runs VOD e linear
- [ ] [AUD-09](AUD-09-non-atomic-publish-set.md): Conjunto publicado não troca de uma vez
- [x] [AUD-10](AUD-10-silent-single-point-of-failure.md): Laptop e um disco são ponto único de falha, sem alarme
- [x] [AUD-11](AUD-11-daily-dropped-on-busy-lock.md): Daily descartado quando o lock dos jobs pesados está ocupado
- [x] [AUD-12](AUD-12-continuous-deploy-disruption.md): Deploy contínuo derruba o serviço a cada merge
- [x] [AUD-13](AUD-13-three-code-versions.md): Três versões de código rodando ao mesmo tempo
- [ ] [AUD-14](AUD-14-chunk-delta-illusory.md): Delta por chunk do catálogo v2 é ilusório
- [ ] [AUD-15](AUD-15-android-catalog-in-heap.md): Android monta o catálogo inteiro no heap
- [ ] [AUD-16](AUD-16-business-logic-triplicated.md): Lógica de negócio triplicada em Python, TypeScript e Kotlin
- [ ] [AUD-17](AUD-17-pwa-media-through-host.md): PWA passa todo vídeo e logo pelo host
- [ ] [AUD-18](AUD-18-read-routes-without-http-cache.md): Rotas de leitura sem cache HTTP, com gzip por pedido e varredura linear
- [x] [AUD-19](AUD-19-funnel-not-measured.md): Funil não mede canais, títulos nem fases do validate
- [x] [AUD-20](AUD-20-reports-overwritten-divergent-counts.md): Relatórios sobrescritos e contagens divergentes entre estágios
- [x] [AUD-21](AUD-21-first-pass-loses-transients.md): 1ª passagem perde 1 em cada 3 transitórios e o timeout corta a cauda
- [x] [AUD-22](AUD-22-valid-cache-publishes-dead.md): Cache de válido por 7 dias publica URL morta
- [x] [AUD-23](AUD-23-manual-blocks-without-ttl.md): Bloqueios manuais permanentes e sem custo medido
- [ ] [AUD-24](AUD-24-wasted-stage-time.md): Tempo gasto à toa em merge, normalize e perfis
- [x] [AUD-25](AUD-25-enrich-never-converges.md): Enrich não converge e deixa as séries de fora
- [x] [AUD-26](AUD-26-metadata-key-without-year.md): Chave da ficha VOD ignora o ano
- [x] [AUD-27](AUD-27-tmdb-match-misses.md): Casamento com o TMDB falha em títulos grandes
- [x] [AUD-28](AUD-28-vod-title-dedup.md): Catálogo VOD sem dedup de título e com séries fragmentadas
- [ ] [AUD-29](AUD-29-vod-cadence-coupling.md): Cadência semanal do VOD e acoplamento ao daily
- [x] [AUD-30](AUD-30-vod-genres-fragmented.md): Gêneros de VOD fragmentados
- [ ] [AUD-31](AUD-31-vod-search-like-scan.md): Busca VOD com LIKE varre 469 MB a cada tecla
- [ ] [AUD-32](AUD-32-addons-no-playable-gain.md): Addons não acrescentam título tocável e são agregados no host
- [x] [AUD-33](AUD-33-host-serves-stale-state.md): Host serve estado velho na aba Operações
- [x] [AUD-34](AUD-34-latent-double-scheduling.md): Agendamento em dobro latente no compose
- [x] [AUD-35](AUD-35-sunday-backup-collision.md): Backup de domingo colide com o VOD
- [ ] [AUD-36](AUD-36-config-three-layers-two-hosts.md): Configuração em três camadas e duas máquinas
- [ ] [AUD-37](AUD-37-vod-run-cost.md): Custo do run VOD e artefatos redundantes
- [ ] [AUD-38](AUD-38-publish-polling-waste.md): Publicação por polling a cada 5 minutos
- [ ] [AUD-39](AUD-39-delivery-contract-v3.md): Contrato de entrega v3: snapshot compacto, API com ETag e play direto
- [ ] [AUD-40](AUD-40-minimal-topology.md): Topologia mínima: runner único, bot no host e pacote por run
- [x] [AUD-41](AUD-41-country-scope-entry-filter.md): Runs só com canais brasileiros: filtro de país por entrada no normalize
- [x] [AUD-42](AUD-42-run-history-frozen-on-host.md): Execuções do host paradas desde a migração do cálculo
- [x] [AUD-43](AUD-43-revive-undoes-operator-archive.md): Revive automático desfaz fontes arquivadas pelo operador
- [x] [AUD-44](AUD-44-config-change-reads-as-critical.md): Mudança deliberada de fontes vira degradação crítica
- [x] [AUD-45](AUD-45-funnel-step-not-recorded.md): Passo funnel do pós-publicação não é gravado no run-state
- [x] [AUD-46](AUD-46-watchdog-progress-line-as-alert.md): Watchdog manda linha de progresso no lugar do alerta
- [x] [AUD-47](AUD-47-telegram-number-format.md): Mensagens do Telegram com números em três formatos
- [x] [AUD-48](AUD-48-telegram-audit-log-truncated.md): Registro do Telegram guarda só 240 caracteres por mensagem
- [x] [AUD-49](AUD-49-quarantine-probe-first-hosts.md): Vigia de quarentena julga a fonte pelos três primeiros hosts da lista
- [x] [AUD-50](AUD-50-telegram-message-leftovers.md): Mensagens do Telegram: duração com ponto de milhar, taxa contra a mediana antiga e aspas escapadas
- [x] [AUD-51](AUD-51-dead-sources-keep-degrading.md): Fonte morta de vez continua no fetch e deixa todo daily degradado
- [x] [AUD-52](AUD-52-daily-publishes-large-drop.md): Daily publica queda grande do catálogo sem trava
- [ ] [AUD-53](AUD-53-v2-warmup-slow.md): Aquecimento do catálogo v2 leva 100 s com montagem de 4 s
- [ ] [AUD-54](AUD-54-v2-round-forgets-scopes.md): Ronda do v2 esquece os países pedidos quando o control-room reinicia
- [x] [AUD-55](AUD-55-box-channel-count-drop.md): Caixa de TV mostra menos canais com o catálogo cheio do que com o reduzido
- [x] [AUD-56](AUD-56-fetch-cache-never-expires.md): Cache de fonte não expira para uma fonte que continua vazia

## Critérios de aceite

- [ ] Todas as filhas `Done` ou descartadas com decisão registrada.
- [ ] Funil de canais e títulos (AUD-19) medido antes e depois, com os runs citados.
- [ ] Filmes distintos publicados acima de 50% da entrada e nenhuma URL linear fora de teste na full.
- [ ] Hub e Android com o mesmo catálogo, pelo contrato v3.

## Notas

- Ordem por fase (0 a 3) no [S00](../sprints/S00.md); AUD-19 e AUD-20 vêm primeiro, porque são a régua dos benchmarks.
- Nomes de host de fontes IPTV citados na auditoria ficam no `TODO.md` local.
