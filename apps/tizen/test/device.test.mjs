import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs'
import { spawnSync, execFileSync } from 'node:child_process'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

test('Instalação isolada · exige assinatura e instala e abre somente no serial selecionado', t => {
  const root = resolve(import.meta.dirname, '../../..')
  const tmp = mkdtempSync(join(tmpdir(), 'sw-widget-'))
  t.after(() => rmSync(tmp, {recursive:true, force:true}))
  const tools = join(tmp, 'tools')
  mkdirSync(tools)
  const env = { PATH: process.env.PATH, HOME: tmp, TIZEN_SDK: tmp, TIZEN_TV_IP: '192.0.2.1' }
  const run = (...args) => spawnSync(join(root, 'tools/tizen_device.sh'), args, { env, cwd: tmp, encoding: 'utf8' })
  for (const name of ['sdb', 'tizen']) {
    writeFileSync(join(tools, name), '#!/bin/sh\necho "' + name + ' $*" >> commands\n' +
      'if [ "$1" = devices ]; then echo "192.0.2.1:26101 device TV"; fi\n', {mode:0o755})
  }
  assert.match(run('install').stderr, /TIZEN_PROFILE/)
  writeFileSync(join(tmp, 'config.xml'), readFileSync(join(root, 'apps/tizen/config.xml')))
  const file = join(tmp, 'TV.wgt')
  execFileSync('zip', ['-q', file, 'config.xml'], {cwd: tmp})
  assert.match(run('install', file).stderr, /Assinatura incompleta/)
  for (const name of ['author-signature.xml', 'signature1.xml']) writeFileSync(join(tmp, name), 'fixture')
  execFileSync('zip', ['-q', file, 'author-signature.xml', 'signature1.xml'], {cwd: tmp})
  const result = run('install', file)
  assert.equal(result.status, 0, result.stderr)
  assert.deepEqual(readFileSync(join(tmp, 'commands'), 'utf8').trim().split('\n'), [
    'sdb connect 192.0.2.1:26101', 'sdb devices',
    'tizen install -n TV.wgt -s 192.0.2.1:26101 -- ' + tmp,
    'tizen run -p SwTvQ80A01 -s 192.0.2.1:26101'
  ])
})
