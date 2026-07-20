# Changelog

Todas as mudanças relevantes deste projeto serão registradas aqui.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/)
e o projeto adota [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

## [1.1.6] - 2026-07-20

### Adicionado

- Avanço contínuo do catálogo ativo após cada snapshot aprovado, com fallback
  seguro para shadow quando a evidência estiver inválida.
- Retenção automática de snapshots e relatórios, saúde semanal de fontes,
  adoção de logos acessíveis e comandos operacionais ampliados no bot.
- Métricas históricas de cache, blocklist, circuit breaker e itens não testados,
  com vigia de frescor e coerência do dashboard.

### Alterado

- Cache de falhas definitivas usa backoff progressivo para streams mortos
  crônicos, reduzindo sondas repetidas.
- Deploy preserva configuração mutável do droplet e mescla defaults versionados
  de hosts bloqueados sem reativar fontes em quarentena.
- Sincronização do droplet agora inclui dashboard detalhado e snapshots
  operacionais compactos.

### Corrigido

- Estrutura M3U renderizada é re-registrada após adoção de logos, mantendo a
  comparação semântica do cutover exata.
- `catalog-advance` está disponível em todas as superfícies da CLI.
- Operações mutáveis do bot usam o lock global durante toda a execução e não
  anunciam sucesso quando a CLI falha.
- Publicador de status associa corretamente início e término quando há duas
  execuções diárias no mesmo log.

## [1.1.5] - 2026-07-17

### Adicionado

- Catálogo SQLite v4 com exportação de candidato, comparação de contrato,
  promoção e ativação por ponteiro atômico (`catalog-export`,
  `catalog-compare`, `catalog-promote`, `catalog-activate`,
  `catalog-cutover-status`, `catalog-active-status`, `catalog-rollback`).
- Validação HTTP assíncrona com orçamento adaptativo por host.
- Inventário operacional de logos com cache, ETag/Last-Modified, limites por
  host e proteção contra SSRF.
- Cobertura de logos exposta no Hub (declaradas, acessíveis e candidatas).

### Alterado

- Cache de validação em lote agora é indexado para acelerar hits repetidos.

### Corrigido

- Revive de fontes saudáveis que estavam em quarentena.
- Endurecimento do launcher do droplet.
- Limite de tempo nas requisições de coleta de logos.

## [1.1.4] - 2026-07-14

### Alterado

- O watchdog agora acompanha fontes configuradas e descobertas, mantém estado
  auditável por fonte e faz sondas de quarentena em paralelo limitado.

### Corrigido

- Relatórios de fetch ausentes, inválidos ou desatualizados não apagam mais o
  estado de fontes ativas: geram um alerta único de cobertura parcial.
- Fonte ativa ausente do manifesto de fetch agora é reportada explicitamente.
- Falhas internas do vigia não são mais ocultadas pelo watchdog.
- A CI Android deixou de restaurar transforms do Gradle, evitando a corrupção
  de cache que derrubou os dois pipelines anteriores.

## [1.1.3] - 2026-07-13

### Corrigido

- Build de release Android falhava em `:app:packageRelease` com
  `Cannot invoke "Build_gradle.getReleaseKeystore()" because "this.this$0"
  is null` (job `package-android` da tag `v1.1.0`). O bloco
  `tasks.configureEach { doFirst { check(...) } }` capturava variáveis do
  objeto-script, incompatíveis com o configuration cache do Gradle;
  removido em favor da validação do CI e das mensagens próprias do AGP.
- Teste `HubPanel` quebrava a cada bump de versão por asserção com a
  string hardcoded (`'v1.1.0'`). Agora importa `VERSION` do próprio
  componente; o `VERSION` passou a ser exportado e a regex do checker de
  release acompanhou a mudança.

## [1.1.2] - 2026-07-13

### Corrigido

- Release não publicado. A tag `v1.1.2` falhou no `vitest` porque o teste
  `HubPanel` ainda referenciava a versão anterior; substituída por
  `v1.1.3`.

## [1.1.1] - 2026-07-13

### Corrigido

- Release não publicado. A tag `v1.1.1` foi criada com bump de versão
  incompleto e falhou no job `release-metadata`
  (`tools/check_release_metadata.py`); substituída por `v1.1.2`.

## [1.1.0] - 2026-07-12

### Adicionado

- Página de Operações no Hub para saúde do backend, validação, pipeline e Kodi.
- Documentação de contribuição, segurança, conduta e automação de releases.
- Preparação da distribuição binária `streamworks-bin` pelo AUR.
- Matriz de pacotes Linux/Android, checksums, SBOM e espelho binário público.

### Alterado

- Integração Electron–Python agora inicia operações por `src/iptv_ops.py` e
  acompanha cada execução por identificador próprio.
- Estado de jobs, cancelamento, restauração da interface e reinício do backend
  ficaram mais resilientes.
- Resposta de estatísticas passou a usar o ranking compacto.
- Pacotes Linux agora incorporam um runtime CPython 3.11 verificável.

### Corrigido

- Comandos de validação e pipeline quebrados após a reorganização de pastas.
- Autenticação por cookie com header Electron obsoleto.
- Configuração Tor, cancelamento por grupo de processos e respostas do Kodi.

## [1.0.0] - 2026-06-15

### Adicionado

- Primeira release pública do StreamWorks Hub, pipeline Python e aplicativo
  Android/Android TV.

[Não lançado]: https://gitlab.com/bernardopg/streamworks/-/compare/v1.1.6...main
[1.1.6]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.6
[1.1.5]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.5
[1.1.4]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.4
[1.1.3]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.3
[1.1.2]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.2
[1.1.1]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.1
[1.1.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.1.0
[1.0.0]: https://gitlab.com/bernardopg/streamworks/-/releases/v1.0.0
