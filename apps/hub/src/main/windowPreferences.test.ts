import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { dirname, join } from 'path'
import { afterEach, describe, expect, it } from 'vitest'
import { loadWindowPreferences, saveWindowPreferences } from './windowPreferences'

const fallback = { minimizeToTray: false }
const directories: string[] = []

function preferenceFile(): string {
  const directory = mkdtempSync(join(tmpdir(), 'streamworks-window-preferences-'))
  directories.push(directory)
  return join(directory, 'settings', 'window.json')
}

afterEach(() => directories.splice(0).forEach(directory => rmSync(directory, { recursive: true, force: true })))

describe('window preferences', () => {
  it('persiste a opção de minimizar para a bandeja', () => {
    const file = preferenceFile()

    expect(saveWindowPreferences(file, { minimizeToTray: true })).toBe(true)
    expect(loadWindowPreferences(file, fallback)).toEqual({ minimizeToTray: true })
  })

  it('mantém o padrão para arquivo inválido ou sem a opção esperada', () => {
    const file = preferenceFile()
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, '{ inválido', 'utf-8')
    expect(loadWindowPreferences(file, fallback)).toEqual(fallback)

    writeFileSync(file, JSON.stringify({ unrelated: true }), 'utf-8')
    expect(loadWindowPreferences(file, fallback)).toEqual(fallback)
  })
})
