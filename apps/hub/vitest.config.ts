import { resolve } from 'path'
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@': resolve(import.meta.dirname, 'src/renderer/src') },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/renderer/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    // Testes com muitas interações de userEvent passam de 5 s (padrão) quando o
    // runner local roda dois jobs em paralelo com cobertura v8: o
    // ProfilePanel estourou o limite no pipeline 2915250160 sem falha real.
    testTimeout: 15_000,
    coverage: {
      provider: 'v8',
      // Sem `all`: removido no Vitest 4. O relatório volta a cobrir arquivos
      // não testados por causa do `include` abaixo, que é o substituto oficial.
      reporter: ['text', 'html', 'json-summary', 'cobertura', 'lcovonly'],
      reportsDirectory: './coverage',
      include: ['src/renderer/src/**/*.{ts,tsx}'],
      exclude: [
        'src/renderer/src/**/*.test.{ts,tsx}',
        'src/renderer/src/main.tsx',
        'src/renderer/src/types/**',
      ],
      // Re-baseados no Vitest 4, que tornou o `experimentalAstAwareRemapping`
      // o único método de remapeamento. Não houve perda de cobertura: os mesmos
      // 37 arquivos e os mesmos 237 testes: o que mudou foi o denominador. O v3
      // reportava aproximação por linha para tudo (statements == lines == 5469),
      // enquanto o v4 conta o que existe de fato — 2508 statements, 2047 ramos
      // (+27%) e 736 funções (+137%). Os números menores são os honestos; as
      // margens sobre o valor medido são as mesmas de antes (~4 pontos em
      // linhas/statements, ~3 em ramos, ~10 em funções).
      // T2 (2026-11-14): medido 90,0% statements, 82,9% ramos, 88,3% funções e
      // 93,0% linhas. Pisos ~2 pontos abaixo para absorver variação do v8 sem
      // deixar a cobertura voltar aos 84% anteriores.
      // COV-07 (2026-12-11): medido 95,36% linhas, 92,97% statements,
      // 90,47% funções e 87,97% ramos. Pisos ~2 pontos abaixo, como antes.
      thresholds: {
        lines: 93,
        functions: 88,
        branches: 86,
        statements: 91,
      },
    },
  },
})
