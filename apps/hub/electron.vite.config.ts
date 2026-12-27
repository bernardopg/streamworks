import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { resolve } from "path";
import type { Plugin } from "vite";
import { defineConfig, externalizeDepsPlugin } from "electron-vite";
import react from "@vitejs/plugin-react";

// Os dois pacotes já distribuem módulos ESM completos e minificados. Sirva-os
// localmente e só no primeiro play daquele formato. O orçamento corresponde ao
// que o Control Room entrega com gzip, sem retirar legendas, áudio ou ClearKey.
const engines = [
  { id: "hls.js", entry: "hls.js/dist/hls.min.mjs", name: "hls", budget: 195_000 },
  { id: "dashjs", entry: "dashjs", name: "dash", budget: 255_000 },
];

function playbackEngines(): Plugin {
  const paths: Record<string, string> = {};
  return {
    name: "streamworks-playback-engines",
    apply: "build",
    config() {
      return {
        build: {
          rollupOptions: {
            external: engines.map(engine => engine.id),
            output: {
              paths: (id: string) => paths[id] ?? id,
              codeSplitting: {
                groups: [{ name: "react", test: /node_modules[\\/](?:react|react-dom|scheduler)[\\/]/ }],
              },
            },
          },
        },
      };
    },
    buildStart() {
      for (const { id, entry, name, budget } of engines) {
        const url = new URL(import.meta.resolve(entry));
        const source = readFileSync(url, "utf8").replace(/\/\/# sourceMappingURL=.*$/, "");
        if (id === "dashjs") {
          this.emitFile({
            type: "asset",
            fileName: "assets/dash.all.min.js.LICENSE.txt",
            source: readFileSync(new URL("dash.all.min.js.LICENSE.txt", url)),
          });
        }
        const bytes = gzipSync(source, { level: 9 }).length;
        if (bytes > budget) this.error(`${id}: ${bytes} bytes gzip excedem o limite de ${budget}`);
        const hash = createHash("sha256").update(source).digest("hex").slice(0, 12);
        const file = `${name}-${hash}.js`;
        this.emitFile({ type: "asset", fileName: "assets/" + file, source });
        paths[id] = "./" + file;
      }
    },
  };
}

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        output: {
          format: "cjs",
          entryFileNames: "index.cjs",
        },
      },
    },
  },
  renderer: {
    resolve: {
      alias: {
        "@": resolve("src/renderer/src"),
      },
    },
    plugins: [react(), playbackEngines()],
    // O electron-vite não minifica por padrão: o index.js saía com 1,07 MB e
    // 22 mil linhas, servido também à PWA pela rede local. Sourcemap fica de
    // fora do pacote para não dobrar o tamanho.
    build: {
      // Vite 8: minificador nativo (Oxc); esbuild virou dependência opcional.
      minify: true,
      cssMinify: true,
      // Só a medição de cobertura do E2E precisa deles (COV-12).
      sourcemap: process.env.HUB_E2E_COVERAGE_DIR ? "hidden" : false,
    },
    css: {
      postcss: resolve("postcss.config.js"),
    },
  },
});
