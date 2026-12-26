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
      include: ['src/renderer/src/**/*.{ts,tsx}', 'src/main/**/*.ts', 'src/preload/**/*.ts'],
      exclude: [
        'src/**/*.test.{ts,tsx}',
        'src/**/*.d.ts',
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
      // COV-07 (2026-12-11): medido 97,01% linhas, 94,90% statements,
      // 92,72% funções e 90,38% ramos. Pisos ~2 pontos abaixo, como antes.
      // COV-08: cada alvo tem piso próprio para que a média do Hub não
      // esconda regressões no renderer nem na ponte pequena do preload.
      thresholds: {
        'src/renderer/src/**': { lines: 95, functions: 90, branches: 88, statements: 92 },
        'src/main/**': { lines: 89.1, functions: 84.9, branches: 77.4, statements: 85.7 },
        'src/preload/**': { lines: 99.5, functions: 99.5, branches: 99.5, statements: 99.5 },
      },
    },
  },
})
