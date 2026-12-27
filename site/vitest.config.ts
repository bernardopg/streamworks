/// <reference types="vitest/config" />
import { getViteConfig } from "astro/config";

// `getViteConfig` traz o compilador do Astro: os testes importam `.astro` e o
// conteúdo dos documentos como o build faz.
export default getViteConfig({
  test: {
    include: ["tests/**/*.test.ts"],
    globalSetup: "tests/content.setup.ts",
    environment: "node",
  },
});
