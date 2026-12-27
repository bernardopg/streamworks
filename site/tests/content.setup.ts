import { execFileSync } from "node:child_process";

// Dentro do Vite do Astro, "astro" é outro módulo, sem `sync`: vai num Node à parte.
const SYNC = `import { sync } from "astro"; await sync({ cacheDir: "./.astro/", logLevel: "error" });`;

/**
 * Carrega os documentos antes dos testes, como o build faz.
 *
 * O Vitest liga o Vite em modo de desenvolvimento, em que o Astro lê a coleção
 * de `.astro/`; o `sync` grava em `cacheDir`. Sem apontar um para o outro, a
 * coleção chega vazia.
 */
export default function setup(): void {
  execFileSync(process.execPath, ["--input-type=module", "--eval", SYNC], { stdio: "inherit" });
}
