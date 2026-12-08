# Documentação StreamWorks

A documentação é organizada por responsabilidade. O [README principal](../README.md)
contém somente instalação, visão geral e comandos de entrada.

## Plataformas

- [StreamWorks Hub](platforms/hub.md) — desktop Electron e interface unificada.
- [Web e iOS](platforms/web-ios.md) — PWA, Safari e acesso pela rede.
- [Android e Android TV](platforms/android.md) — modos, build, assinatura e downgrade.
- [Distribuição Android](platforms/android-distribution.md) — canais, assinatura e publicação.

## Arquitetura

- [Visão geral](architecture/overview.md) — componentes, topologia de frontend e fluxo de dados.
- [Organograma dos pipelines](architecture/pipelines-organograma.html) — visão interativa de fontes, streams, EPG, logos, catálogo e operações.
- [Playback](architecture/playback.md) — HLS, MPEG-TS, DASH, transcode e mpv.
- [Autenticação do catálogo e contrato v2](catalog-auth-v2.md) — modelo de ameaça, tokens e chunks.

## Operação e referência

- [Comandos](reference/commands.md) — referência completa da CLI.
- [Configuração](reference/configuration.md) — fontes, filtros, perfis e ambiente.
- [Contratos do catálogo](reference/catalog-contracts.md) — versões, compatibilidade e matriz de testes.
- [Identidade visual e media kit](reference/brand.md) — símbolo, cores, tipografia e peças de divulgação.
- [Ícones](reference/icons.md) — mestres SVG, pipeline por plataforma e adaptive icons.
- [Catálogo e snapshots](operations/catalog.md) — integridade, retenção, cutover e recuperação.
- [Stack Docker local](operations/docker-local.md) — substituição do droplet, estado recuperado, HTTPS e limpeza do host.
- [Dashboard do control-room](operations/control-room.md) — seções, modo offline, payload e testes de browser.
- [Observabilidade](operations/observability.md) — Telegram, watchdog, métricas e diagnóstico.
- [Kodi](integrations/kodi.md) — IPTV Simple e inputstreams.
- [Addons](integrations/addons.md) — instalar por URL, limites, addon na rede local e addon de exemplo.
- [CI/CD e releases](ci-cd-release.md) — pipelines, regras do `main`, auto-merge, fuzzing, artefatos, releases e AUR.

## Comunidade e governança

- [Como contribuir](../CONTRIBUTING.md) — ambiente, testes e pull requests.
- [Política de segurança](../SECURITY.md) — versões suportadas e reporte privado.
- [OpenSSF Best Practices](reference/openssf-best-practices.md) — respostas e evidências dos critérios do selo.
- [Código de Conduta](../CODE_OF_CONDUCT.md) — comportamento e aplicação.
- [Changelog](../CHANGELOG.md) — histórico em Keep a Changelog e SemVer.
- [Licença MIT](../LICENSE) — termos de uso e distribuição.

Planos temporários, relatórios de sessão e listas históricas não fazem parte da
documentação versionada. Decisões duráveis devem ser incorporadas ao documento
da área correspondente.
