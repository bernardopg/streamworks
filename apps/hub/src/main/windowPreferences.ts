import { mkdirSync, readFileSync, writeFileSync } from 'fs'
import { dirname } from 'path'

export interface WindowPreferences {
  minimizeToTray: boolean
}

export function loadWindowPreferences(
  filePath: string,
  fallback: WindowPreferences,
): WindowPreferences {
  try {
    const parsed: unknown = JSON.parse(readFileSync(filePath, 'utf-8'))
    if (typeof parsed !== 'object' || parsed === null) return fallback
    const stored = parsed as Partial<WindowPreferences>
    return typeof stored.minimizeToTray === 'boolean'
      ? { minimizeToTray: stored.minimizeToTray }
      : fallback
  } catch {
    return fallback
  }
}

/** Persiste somente preferências de janela; falhar aqui não pode fechar o Hub. */
export function saveWindowPreferences(filePath: string, preferences: WindowPreferences): boolean {
  try {
    mkdirSync(dirname(filePath), { recursive: true })
    writeFileSync(filePath, `${JSON.stringify(preferences, null, 2)}\n`, 'utf-8')
    return true
  } catch {
    return false
  }
}
