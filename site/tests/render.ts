import { experimental_AstroContainer as AstroContainer } from "astro/container";
import { JSDOM } from "jsdom";
import * as docPage from "../src/pages/docs/[slug].astro";

const SITE = "https://site.example";

type Page = Parameters<AstroContainer["renderToString"]>[0];

/** Renderiza a página como o build e devolve o documento pronto para consulta. */
export async function renderPage(page: Page, path = "/", props: Record<string, unknown> = {}): Promise<JSDOM> {
  const container = await AstroContainer.create({ astroConfig: { site: SITE } });
  const url = new URL(path, SITE);
  const html = await container.renderToString(page, { props, request: new Request(url) });
  return new JSDOM(html, { url: url.href });
}

/** Página de um documento do repositório, com a coleção de verdade. */
export async function renderDoc(slug: string): Promise<JSDOM> {
  const paths = await docPage.getStaticPaths();
  const found = paths.find((item) => item.params.slug === slug);
  if (!found) throw new Error(`documento sem página: ${slug}`);
  return renderPage(docPage.default, `/docs/${slug}/`, found.props);
}
