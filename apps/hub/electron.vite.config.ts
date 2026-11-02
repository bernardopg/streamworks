import { resolve } from "path";
import { defineConfig, externalizeDepsPlugin } from "electron-vite";
import react from "@vitejs/plugin-react";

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
    plugins: [react()],
    // O electron-vite não minifica por padrão: o index.js saía com 1,07 MB e
    // 22 mil linhas, servido também à PWA pela rede local. Sourcemap fica de
    // fora do pacote para não dobrar o tamanho.
    build: {
      // Vite 8: minificador nativo (Oxc); esbuild virou dependência opcional.
      minify: true,
      cssMinify: true,
    },
    css: {
      postcss: resolve("postcss.config.js"),
    },
  },
});
