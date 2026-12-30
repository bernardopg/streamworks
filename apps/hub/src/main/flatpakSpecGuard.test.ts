import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, join, resolve } from 'node:path'
import { afterEach, beforeEach, expect, it } from 'vitest'

// e2e/flatpak.spec.ts mexe no perfil do Flatpak instalado. Aqui o Playwright de
// verdade o carrega com uma pasta pessoal e um `flatpak` falsos.
const ID = 'br.com.bebitterbebetter.streamworks'
const hub = resolve(import.meta.dirname, '../..')
let home: string
beforeEach(() => { home = mkdtempSync(join(tmpdir(), 'hub-perfil-')) })
afterEach(() => rmSync(home, { recursive: true, force: true }))

const run = (environment: Record<string, string>) => {
  const bin = join(home, 'bin')
  mkdirSync(bin)
  writeFileSync(join(bin, 'flatpak'), `#!/bin/sh\necho "$*" >> '${home}/chamadas'\nexit 1\n`, { mode: 0o755 })
  return spawnSync(process.execPath, [join(hub, 'node_modules/@playwright/test/cli.js'), 'test', 'e2e/flatpak.spec.ts',
    '--project=demais', '--reporter=line', `--output=${home}/saida`, ...(environment.LIST ? ['--list'] : [])], {
    cwd: hub, encoding: 'utf8', timeout: 12_000,
    env: { ...process.env, HOME: home, PATH: `${bin}${delimiter}${process.env.PATH}`, STREAMWORKS_HUB_FLATPAK: ID,
      STREAMWORKS_HUB_FLATPAK_DISPOSABLE: '', ...environment },
  })
}

it('recusa um perfil com dados sem tocar nele nem no app aberto', () => {
  const workspace = join(home, '.var/app', ID, 'config/streamworks/workspace/config')
  mkdirSync(workspace, { recursive: true })
  writeFileSync(join(workspace, 'sources.txt'), 'fontes da pessoa\n')
  writeFileSync(join(workspace, '../../backend-port'), '18472')
  const done = run({})
  expect(done.status).toBe(1)
  expect(done.stdout + done.stderr).toContain('STREAMWORKS_HUB_FLATPAK_DISPOSABLE=1')
  expect(existsSync(join(home, 'chamadas'))).toBe(false)
  expect(readFileSync(join(workspace, 'sources.txt'), 'utf8')).toBe('fontes da pessoa\n')
  expect(readdirSync(workspace)).toEqual(['sources.txt'])
  expect(readFileSync(join(workspace, '../../backend-port'), 'utf8')).toBe('18472')
})

it('aceita o perfil declarado descartável e a máquina sem perfil', () => {
  expect(run({ LIST: '1' }).status).toBe(0)
  mkdirSync(join(home, '.var/app', ID, 'config'), { recursive: true })
  rmSync(join(home, 'bin'), { recursive: true })
  const done = run({ LIST: '1', STREAMWORKS_HUB_FLATPAK_DISPOSABLE: '1' })
  expect(done.status, done.stdout + done.stderr).toBe(0)
})
