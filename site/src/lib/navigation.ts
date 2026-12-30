// Documentos do repositório publicados no site, na ordem da barra lateral.
// Fora da lista ficam de propósito as pesquisas, planos internos e relatórios
// de execução (docs/research, migração, performance, validation-baseline...).

export interface DocItem {
  title: string;
  /** Caminho a partir da raiz do repositório. */
  source: string;
  slug: string;
}

export interface DocSection {
  section: string;
  items: DocItem[];
}

export const navigation: DocSection[] = [
  {
    section: "Comece aqui",
    items: [
      { title: "Visão geral", source: "README.md", slug: "visao-geral" },
      { title: "Arquitetura", source: "docs/architecture/overview.md", slug: "arquitetura" },
      { title: "Playback e fallbacks", source: "docs/architecture/playback.md", slug: "playback" },
    ],
  },
  {
    section: "Plataformas",
    items: [
      { title: "Hub desktop", source: "docs/platforms/hub.md", slug: "hub" },
      { title: "Web e iOS", source: "docs/platforms/web-ios.md", slug: "web-ios" },
      { title: "Android e Android TV", source: "docs/platforms/android.md", slug: "android" },
      {
        title: "Distribuição Android",
        source: "docs/platforms/android-distribution.md",
        slug: "android-distribuicao",
      },
      { title: "Samsung TV e TizenBrew", source: "docs/platforms/samsung-tizen.md", slug: "samsung-tizen" },
      { title: "Kodi", source: "docs/integrations/kodi.md", slug: "kodi" },
      { title: "Addons", source: "docs/integrations/addons.md", slug: "addons" },
    ],
  },
  {
    section: "Configurar",
    items: [
      { title: "Configuração", source: "docs/reference/configuration.md", slug: "configuracao" },
      { title: "Comandos", source: "docs/reference/commands.md", slug: "comandos" },
      {
        title: "Contratos do catálogo",
        source: "docs/reference/catalog-contracts.md",
        slug: "contratos-do-catalogo",
      },
    ],
  },
  {
    section: "Operar um servidor",
    items: [
      { title: "Stack Docker", source: "docs/operations/docker-local.md", slug: "docker" },
      {
        title: "Configuração ao vivo",
        source: "docs/operations/live-configuration.md",
        slug: "configuracao-ao-vivo",
      },
      { title: "Catálogo e snapshots", source: "docs/operations/catalog.md", slug: "catalogo" },
      { title: "Control room", source: "docs/operations/control-room.md", slug: "control-room" },
      {
        title: "Observabilidade e Telegram",
        source: "docs/operations/observability.md",
        slug: "observabilidade",
      },
    ],
  },
  {
    section: "Projeto",
    items: [
      { title: "Novidades (changelog)", source: "CHANGELOG.md", slug: "changelog" },
      { title: "CI/CD e releases", source: "docs/ci-cd-release.md", slug: "ci-cd-e-releases" },
      { title: "Cobertura de testes", source: "COVERAGE.md", slug: "cobertura" },
      { title: "Roadmap", source: ".tasks/ROADMAP.md", slug: "roadmap" },
      { title: "Segurança", source: "SECURITY.md", slug: "seguranca" },
      { title: "Contribuir", source: "CONTRIBUTING.md", slug: "contribuir" },
      { title: "Identidade visual", source: "docs/reference/brand.md", slug: "marca" },
      { title: "Ícones", source: "docs/reference/icons.md", slug: "icones" },
      {
        title: "OpenSSF Best Practices",
        source: "docs/reference/openssf-best-practices.md",
        slug: "openssf",
      },
    ],
  },
];

export const docs: (DocItem & { section: string })[] = navigation.flatMap((s) =>
  s.items.map((item) => ({ ...item, section: s.section })),
);

export const bySource = new Map(docs.map((d) => [d.source, d]));
export const bySlug = new Map(docs.map((d) => [d.slug, d]));

export const docUrl = (slug: string): string => `/docs/${slug}/`;
