import { defineConfig, devices } from '@playwright/test'

// O job `hub-e2e` do CI roda um grupo por runner (`--project`): em série os
// arquivos somam mais de 10 min. Os dois primeiros isolam os arquivos mais
// demorados; `demais` é o resto, então arquivo novo entra nele sozinho.
const recovery = /(liveRecovery|tracks)\.spec\.ts$/
const fallbacks = /(playbackFallbacks|packagedElectron)\.spec\.ts$/

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  outputDir: 'test-results',
  projects: [
    { name: 'recuperacao', testMatch: recovery },
    { name: 'alternativas', testMatch: fallbacks },
    { name: 'demais', testIgnore: [recovery, fallbacks] },
  ],
  reporter: process.env.CI ? [['line'], ['junit', { outputFile: 'test-results/junit.xml' }]] : 'list',
  use: {
    ...devices['Desktop Chrome'],
    headless: true,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    video: 'retain-on-failure',
  },
})
