import { mkdirSync, readFileSync, writeFileSync } from 'fs'
import { dirname } from 'path'

export interface WindowBounds {
  x: number
  y: number
  width: number
  height: number
}

export interface WindowPreferences {
  minimizeToTray: boolean
  /** Último tamanho/posição "normal" (fora de maximizado/tela cheia). */
  bounds?: WindowBounds
  maximized?: boolean
}

// 980 px ficava abaixo do breakpoint de 1024 px do layout: a janela padrão
// abria com o menu lateral recolhido em gaveta. 1280×800 cabe em 1366×768
// depois do ajuste à área útil.
export const DEFAULT_WINDOW_SIZE = { width: 1280, height: 800 }
export const MIN_WINDOW_SIZE = { width: 720, height: 560 }

function finite(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function parseBounds(value: unknown): WindowBounds | undefined {
  if (typeof value !== 'object' || value === null) return undefined
  const { x, y, width, height } = value as Partial<WindowBounds>
  if (!finite(x) || !finite(y) || !finite(width) || !finite(height)) return undefined
  if (width < MIN_WINDOW_SIZE.width || height < MIN_WINDOW_SIZE.height) return undefined
  return { x: Math.round(x), y: Math.round(y), width: Math.round(width), height: Math.round(height) }
}

export function loadWindowPreferences(
  filePath: string,
  fallback: WindowPreferences,
): WindowPreferences {
  try {
    const parsed: unknown = JSON.parse(readFileSync(filePath, 'utf-8'))
    if (typeof parsed !== 'object' || parsed === null) return fallback
    const stored = parsed as Partial<WindowPreferences>
    const preferences: WindowPreferences = {
      minimizeToTray: typeof stored.minimizeToTray === 'boolean' ? stored.minimizeToTray : fallback.minimizeToTray,
    }
    const bounds = parseBounds(stored.bounds)
    if (bounds) preferences.bounds = bounds
    if (stored.maximized === true) preferences.maximized = true
    return preferences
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

/**
 * Tamanho/posição de abertura. Sem histórico, usa o padrão limitado à área
 * útil do monitor principal. Com histórico, mantém o tamanho (limitado ao
 * maior monitor) e só reaproveita a posição se o centro da janela ainda cair
 * em algum monitor — evita abrir fora da tela depois de desconectar um.
 */
export function initialWindowBounds(
  saved: WindowBounds | undefined,
  workAreas: WindowBounds[],
): { width: number; height: number; x?: number; y?: number } {
  const primary = workAreas[0]
  const maxWidth = Math.max(MIN_WINDOW_SIZE.width, ...workAreas.map(area => area.width))
  const maxHeight = Math.max(MIN_WINDOW_SIZE.height, ...workAreas.map(area => area.height))
  if (!saved) {
    return {
      width: Math.max(MIN_WINDOW_SIZE.width, Math.min(DEFAULT_WINDOW_SIZE.width, primary?.width ?? DEFAULT_WINDOW_SIZE.width)),
      height: Math.max(MIN_WINDOW_SIZE.height, Math.min(DEFAULT_WINDOW_SIZE.height, primary?.height ?? DEFAULT_WINDOW_SIZE.height)),
    }
  }
  const width = Math.min(saved.width, maxWidth)
  const height = Math.min(saved.height, maxHeight)
  const centerX = saved.x + width / 2
  const centerY = saved.y + height / 2
  const visible = workAreas.some(area =>
    centerX >= area.x && centerX < area.x + area.width && centerY >= area.y && centerY < area.y + area.height)
  return visible ? { width, height, x: saved.x, y: saved.y } : { width, height }
}
