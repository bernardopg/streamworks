// @ts-check
import { defineConfig } from "astro/config";
import sitemap from "@astrojs/sitemap";
import { satteri } from "@astrojs/markdown-satteri";
import { repoLinksPlugin } from "./src/lib/repo-links-plugin.ts";
import { repoAssets } from "./src/lib/repo-assets.ts";

// O site é estático e servido pelo Apache da Hostinger (ver public/.htaccess).
// Os documentos vêm direto do repositório (../docs, ../README.md, ...): o site
// não tem cópia própria, então cada merge no main publica a versão atual.
export default defineConfig({
  site: process.env.SITE_URL ?? "https://streamworks.bebitterbebetter.com.br",
  trailingSlash: "always",
  integrations: [sitemap(), repoAssets()],
  markdown: {
    processor: satteri({ hastPlugins: [repoLinksPlugin] }),
    shikiConfig: { theme: "github-dark-dimmed", wrap: false },
  },
  build: { assets: "_assets", inlineStylesheets: "never" },
  vite: {
    // Nada embutido como data: URI no JS/CSS, para a CSP continuar simples.
    build: { assetsInlineLimit: 0 },
    // Os documentos e as capturas moram fora de site/.
    server: { fs: { allow: [".."] } },
  },
});
