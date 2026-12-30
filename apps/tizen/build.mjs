import { execFileSync } from 'node:child_process'
import { copyFileSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, utimesSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

process.chdir(import.meta.dirname)
const pkg = JSON.parse(readFileSync('package.json'))
const xml = readFileSync('config.xml', 'utf8')
if (!xml.includes('version="' + pkg.version + '"') || !xml.includes('src="' + pkg.appPath + '"')) {
  throw Error('Versão ou página inicial divergente entre o widget e o módulo')
}
// Lista fechada: nunca distribuir perfis locais, logs do Inspector ou testes.
const out = '../../build/tizen'
for (const type of ['module', 'widget']) {
  const root = join(out, type)
  rmSync(root, { recursive: true, force: true })
  mkdirSync(join(root, 'web'), { recursive: true })
  for (const file of ['index.html', 'tv.css', 'app.js', 'player.js', 'catalog.js']) {
    copyFileSync('web/' + file, join(root, 'web', file))
  }
  copyFileSync('../../LICENSE', join(root, 'LICENSE'))
  copyFileSync('../hub/node_modules/hls.js/dist/hls.min.js', join(root, 'web/hls.min.js'))
  copyFileSync('../hub/node_modules/hls.js/LICENSE', join(root, 'web/hls.LICENSE'))
  copyFileSync('../hub/src/renderer/public/icons/icon-512.png', join(root, 'web/icon-512.png'))
  execFileSync('ffmpeg', ['-v', 'error', '-i', join(root, 'web/icon-512.png'),
    '-vf', 'scale=117:117:flags=lanczos', '-frames:v', '1', '-threads', '1', join(root, 'web/icon.png')])
  writeFileSync(join(root, 'web/keys.js'), 'window.tvKeys = ' + JSON.stringify(pkg.keys) + '\n')
  if (type === 'widget') copyFileSync('config.xml', join(root, 'config.xml'))
  else {
    const { scripts, private: local, ...manifest } = pkg
    writeFileSync(join(root, 'package.json'), JSON.stringify(manifest, null, 2) + '\n')
  }
}
// O diretório de entrega é recriado para não anexar pacotes de outro build.
const release = join(out, 'release')
rmSync(release, { recursive: true, force: true })
mkdirSync(release)
execFileSync('npm', ['pack', './' + out + '/module', '--ignore-scripts', '--pack-destination', release])
const [packed] = readdirSync(release)
renameSync(join(release, packed), join(release, 'StreamWorks-TizenBrew.tgz'))

// Ordem e data fixas. O config.xml fica na raiz para a CLI do Tizen.
const widget = join(out, 'widget')
const files = readdirSync(widget, { recursive: true, withFileTypes: true })
  .filter(file => file.isFile())
  .map(file => join(file.parentPath, file.name).slice(widget.length + 1))
  .sort()
for (const file of files) utimesSync(join(widget, file), 946684800, 946684800)
execFileSync('zip', ['-Xq', '../release/StreamWorks-Tizen-widget.zip', ...files], {
  cwd: widget, env: { ...process.env, TZ: 'UTC' }
})
