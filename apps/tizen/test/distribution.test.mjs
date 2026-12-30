import { test } from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

const output = resolve(import.meta.dirname, '../../../build/tizen')
const release = join(output, 'release')
const widget = 'StreamWorks-Tizen-widget.zip'
const brew = 'StreamWorks-TizenBrew.tgz'

test('Distribuição · os dois arquivos contêm exatamente os bytes usados nos E2E', t => {
  assert.deepEqual(readdirSync(release).sort(), [widget, brew])
  const tmp = mkdtempSync(join(tmpdir(), 'streamworks-tizen-'))
  t.after(() => rmSync(tmp, { recursive: true, force: true }))
  execFileSync('unzip', ['-q', join(release, widget), '-d', join(tmp, 'widget')])
  execFileSync('tar', ['-xzf', join(release, brew), '-C', tmp])
  for (const [type, folder] of [['module', 'package'], ['widget', 'widget']]) {
    const root = join(tmp, folder)
    const files = ['LICENSE', type === 'module' ? 'package.json' : 'config.xml', 'web',
      ...['app.js', 'catalog.js', 'hls.LICENSE', 'hls.min.js', 'icon-512.png', 'icon.png',
        'index.html', 'keys.js', 'player.js', 'tv.css'].map(name => 'web/' + name)]
    assert.deepEqual(readdirSync(root, { recursive: true }).sort(), files.sort())
    for (const file of files.filter(name => name !== 'web')) {
      assert.deepEqual(readFileSync(join(root, file)), readFileSync(join(output, type, file)), file)
    }
  }
})
