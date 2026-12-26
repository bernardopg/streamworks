import { describe, expect, it } from 'vitest'
import { launcherReply } from './launcher'

const version = '1.2.3'

describe.each([
  { packaged: true, argv: ['/usr/bin/streamworks'] },
  { packaged: false, argv: ['electron', '/tmp/hub'] },
])('lançador (empacotado=$packaged)', ({ packaged, argv }) => {
  const run = (...args: string[]) => launcherReply([...argv, ...args], packaged, version)

  it.each(['--version', '-V', 'version'])('imprime a versão com %s', flag => {
    expect(run(flag)).toEqual({ code: 0, text: version })
  })

  it.each(['--help', '-h', 'help'])('explica o uso com %s', flag => {
    expect(run(flag)).toEqual({ code: 0, text: expect.stringContaining('--version') })
  })

  it('considera o switch que o AppRun pode inserir antes do comando', () => {
    expect(run('--no-sandbox', '--version')).toEqual({ code: 0, text: version })
  })

  it('recusa comando operacional só no pacote', () => {
    // Em desenvolvimento o argumento pode ser o caminho do app.
    const refusal = { code: 2, text: expect.stringContaining('./streamworks doctor') }
    expect(run('doctor')).toEqual(packaged ? refusal : null)
    expect(run('--no-sandbox', 'doctor')).toEqual(packaged ? refusal : null)
  })

  it('mantém a abertura normal, switches e links de addon', () => {
    expect(run()).toBeNull()
    expect(run('--no-sandbox')).toBeNull()
    expect(run('--ozone-platform=wayland')).toBeNull()
    expect(run('streamworks://addon?url=https%3A%2F%2Fexample.invalid')).toBeNull()
    expect(run('--no-sandbox', 'streamworks:addon?url=--help')).toBeNull()
  })
})
