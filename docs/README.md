# Documentação StreamWorks

A documentação é organizada por responsabilidade. O [README principal](../README.md)
contém somente instalação, visão geral e comandos de entrada.

## Plataformas

- [StreamWorks Hub](platforms/hub.md) — desktop Electron e interface unificada.
- [Hub em Flatpak](platforms/flatpak.md) — build, permissões, limites do sandbox e caminho para o Flathub.
- [Web e iOS](platforms/web-ios.md) — PWA, Safari e acesso pela rede.
- [Android e Android TV](platforms/android.md) — modos, build, assinatura e downgrade.
- [Samsung TV e TizenBrew](platforms/samsung-tizen.md) — preparar, assinar, instalar, testar e depurar.
- [Distribuição Android](platforms/android-distribution.md) — canais, assinatura e publicação.

## Arquitetura

- [Visão geral](architecture/overview.md) — componentes, topologia de frontend e fluxo de dados.
- [Regras do catálogo nos clientes](architecture/duplicated-rules.md) — chamadores, diferenças e vetores de paridade.
- [Organograma dos pipelines](architecture/pipelines-organograma.html) — visão interativa de fontes, streams, EPG, logos, catálogo e operações.
- [Topologia da operação](architecture/minimal-topology.md) — por que os timers ficam e o que saiu.
- [Hub para Windows e macOS](architecture/hub-windows-macos.md) — custo, esforço e recomendação.
- [Playback](architecture/playback.md) — HLS, MPEG-TS, DASH, transcode e mpv.
- [Progresso entre aparelhos](architecture/library-sync.md) — mesclagem por título, exportação, Trakt e SIMKL.
- [Addons: arquitetura](architecture/addons.md) — contrato, agregador, motor de torrent, contas debrid e riscos.
- [Autenticação do catálogo e contrato v2](catalog-auth-v2.md) — modelo de ameaça, tokens e chunks.

## Operação e referência

- [Comandos](reference/commands.md) — referência completa da CLI.
- [Configuração](reference/configuration.md) — fontes, filtros, perfis e ambiente.
- [Contratos do catálogo](reference/catalog-contracts.md) — versões, compatibilidade e matriz de testes.
- [Identidade visual e media kit](reference/brand.md) — símbolo, cores, tipografia e peças de divulgação.
- [Ícones](reference/icons.md) — mestres SVG, pipeline por plataforma e adaptive icons.
- [Catálogo e snapshots](operations/catalog.md) — integridade, retenção, cutover e recuperação.
- [Stack Docker](operations/docker-local.md) — máquina de cálculo e host de publicação, timers, publicação, HTTPS e limpeza.
- [Inventário de VOD em disco](operations/vod-streaming.md) — SQLite temporário do merge e do normalize, espaço exigido e plano das fontes separadas.
- [Dashboard do control-room](operations/control-room.md) — seções, modo offline, payload e testes de browser.
- [Observabilidade](operations/observability.md) — Telegram, watchdog, métricas e diagnóstico.
- [Kodi](integrations/kodi.md) — addon de vídeo, IPTV Simple e inputstreams.
- [Addons](integrations/addons.md) — instalar por URL, limites, addon na rede local e addon de exemplo.
- [CI/CD e releases](ci-cd-release.md) — pipelines, regras do `main`, auto-merge, fuzzing, artefatos, releases e AUR.

## Planos, processo e medições

Documentos de trabalho em andamento. O estado das tarefas vive em
[`.tasks/`](../.tasks/PLANNING.md).

- [Auditoria dos pipelines (2026-12-10)](architecture/pipeline-audit-2026-12-10.md) — raciocínio por trás das tarefas `AUD-*` do sprint S00.
- [Plano Android 7+ e Android TV](platforms/android-tv-plan.md) — alvos, metas de desempenho e memória.
- [Design do app Android](platforms/android-design.md) — auditoria visual e direção do épico `UX-00`.
- [Entrega do app Android](platforms/android-delivery.md) — papéis, bancada e registro de cada tarefa.
- [Benchmarks do app Android](platforms/android-benchmarks.md) — linha de base e antes/depois por tarefa, em aparelho físico.
- [Revisão do app Android](platforms/android-review.md) — revisão nativa e testes no Moto G7.
- [PWA no iPhone e iPad](platforms/mobile-ios-plan.md) — plano das fases de iOS.
- [Roteiro de fluxos por plataforma](platforms/device-flows.md) — o que os testes provam e o que se confere na tela.
- [IzzyOnDroid](platforms/izzyondroid-rfp.md) — pedido de inclusão, ainda não aberto.

## Histórico

Registros de decisões e medições antigas, mantidos pelo contexto. Os números
são da época e não descrevem a operação atual.

- [Saída da DigitalOcean](operations/migracao-digitalocean-exit.md) — análise e plano da migração de 2026-08.
- [Roadmap de performance da validação](operations/performance-roadmap.md) — runs full de 2026-09.
- [Progresso e perfil de runs](operations/run-progress.md) — runner e fila de 2026-10.
- [Baseline de validação](operations/validation-baseline.md) — cortes de 2026-10.
- Pesquisas de fontes de 2026-08 em [`research/`](research/).

## Comunidade e governança

- [Como contribuir](../CONTRIBUTING.md) — ambiente, testes e pull requests.
- [Política de segurança](../SECURITY.md) — versões suportadas e reporte privado.
- [OpenSSF Best Practices](reference/openssf-best-practices.md) — respostas e evidências dos critérios do selo.
- [Código de Conduta](../CODE_OF_CONDUCT.md) — comportamento e aplicação.
- [Changelog](../CHANGELOG.md) — histórico em Keep a Changelog e SemVer.
- [Licença MIT](../LICENSE) — termos de uso e distribuição.

Relatórios de sessão e listas operacionais (hosts, fontes reais) não fazem
parte da documentação versionada. Decisões duráveis devem ser incorporadas ao
documento da área correspondente.
