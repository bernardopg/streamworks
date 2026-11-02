import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { dirname, join } from 'path'
import { afterEach, describe, expect, it } from 'vitest'
import { DEFAULT_WINDOW_SIZE, initialWindowBounds, loadWindowPreferences, saveWindowPreferences } from './windowPreferences'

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

  it('persiste tamanho, posição e maximizado e descarta valores inválidos', () => {
    const file = preferenceFile()
    const bounds = { x: 10.4, y: 20, width: 1400, height: 900 }
    expect(saveWindowPreferences(file, { minimizeToTray: false, bounds, maximized: true })).toBe(true)
    expect(loadWindowPreferences(file, fallback)).toEqual({
      minimizeToTray: false,
      bounds: { x: 10, y: 20, width: 1400, height: 900 },
      maximized: true,
    })

    writeFileSync(file, JSON.stringify({ bounds: { x: 0, y: 0, width: 300, height: 900 }, maximized: 'sim' }), 'utf-8')
    expect(loadWindowPreferences(file, fallback)).toEqual(fallback)
    writeFileSync(file, JSON.stringify({ bounds: { x: 'a' } }), 'utf-8')
    expect(loadWindowPreferences(file, fallback)).toEqual(fallback)
    writeFileSync(file, JSON.stringify({ bounds: null }), 'utf-8')
    expect(loadWindowPreferences(file, fallback)).toEqual(fallback)
    writeFileSync(file, 'null', 'utf-8')
    expect(loadWindowPreferences(file, fallback)).toEqual(fallback)
  })

  it('falha sem exceção quando não consegue gravar', () => {
    const file = preferenceFile()
    mkdirSync(file, { recursive: true })
    expect(saveWindowPreferences(file, fallback)).toBe(false)
  })

  it('calcula o tamanho inicial dentro da área útil dos monitores', () => {
    const laptop = { x: 0, y: 0, width: 1366, height: 728 }
    const external = { x: 1366, y: 0, width: 2560, height: 1400 }
    expect(initialWindowBounds(undefined, [laptop])).toEqual({ width: DEFAULT_WINDOW_SIZE.width, height: 728 })
    expect(initialWindowBounds(undefined, [])).toEqual(DEFAULT_WINDOW_SIZE)
    expect(initialWindowBounds({ x: 1500, y: 100, width: 1600, height: 1000 }, [laptop, external]))
      .toEqual({ x: 1500, y: 100, width: 1600, height: 1000 })
    // Monitor externo desconectado: mantém o tamanho possível, descarta a posição.
    expect(initialWindowBounds({ x: 1500, y: 100, width: 1600, height: 1000 }, [laptop]))
      .toEqual({ width: 1366, height: 728 })
  })
})
