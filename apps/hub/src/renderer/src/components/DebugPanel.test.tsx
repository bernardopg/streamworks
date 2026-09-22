import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import type { LogEntry } from '@/types'
import DebugPanel from './DebugPanel'

type Bridge = NonNullable<Window['electron']>

const entry = (text: string, level: LogEntry['level'] = 'info', source = 'server'): LogEntry =>
  ({ ts: 1_700_000_000_000, level, source, text }) as LogEntry

function installBridge(snapshot: LogEntry[] = []) {
  let push: (log: LogEntry) => void = () => {}
  const bridge = {
    getServerLogs: vi.fn().mockResolvedValue(snapshot),
    clearServerLogs: vi.fn().mockResolvedValue({ ok: true }),
    onServerLog: vi.fn((cb: (log: LogEntry) => void) => { push = cb; return unsub }),
  }
  const unsub = vi.fn()
  Object.defineProperty(window, 'electron', { configurable: true, value: bridge as unknown as Bridge })
  return { bridge, unsub, push: (log: LogEntry) => act(() => push(log)) }
}

const button = (name: RegExp | string) => screen.getByRole('button', { name })

beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})

afterEach(() => {
  Reflect.deleteProperty(window, 'electron')
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('DebugPanel', () => {
  it('captura erros do renderer sem ponte IPC e respeita a pausa', () => {
    render(<DebugPanel />)
    expect(screen.getByText(/Ponte IPC indisponível/)).toBeInTheDocument()
    expect(screen.getByText('Sem logs ainda.')).toBeInTheDocument()

    act(() => {
      console.error('falhou', 42)
      console.warn('cuidado')
      window.dispatchEvent(new ErrorEvent('error', { message: 'boom', filename: 'app.js', lineno: 7 }))
      window.dispatchEvent(Object.assign(new Event('unhandledrejection'), { reason: 'negado' }))
    })
    expect(screen.getByText('falhou 42')).toBeInTheDocument()
    expect(screen.getByText('boom @ app.js:7')).toBeInTheDocument()
    expect(screen.getByText('Unhandled rejection: negado')).toBeInTheDocument()
    expect(button('Todos · 4')).toBeInTheDocument()

    fireEvent.click(button('⏸ Pausar'))
    act(() => console.error('ignorado'))
    expect(screen.queryByText('ignorado')).not.toBeInTheDocument()
    fireEvent.click(button('▶ Retomar'))

    fireEvent.click(button(/^warn ·/))
    expect(screen.getByText('cuidado')).toBeInTheDocument()
    expect(screen.queryByText('falhou 42')).not.toBeInTheDocument()
    fireEvent.click(button(/^info ·/))
    expect(screen.getByText('Sem logs de nível "info".')).toBeInTheDocument()

    fireEvent.click(button('Limpar'))
    fireEvent.click(button(/^Todos/))
    expect(screen.getByText('Sem logs ainda.')).toBeInTheDocument()
  })

  it('mescla snapshot e stream do servidor e cancela a assinatura', async () => {
    const { bridge, unsub, push } = installBridge([entry('snapshot'), entry('origem ?', 'info', 'plugin')])
    const view = render(<DebugPanel />)
    await screen.findByText('snapshot')
    expect(screen.getByText(/Stream de logs do servidor/)).toBeInTheDocument()
    expect(screen.getByText('plugin')).toHaveClass('text-sky-200')

    push(entry('ao vivo', 'error'))
    expect(screen.getByText('ao vivo')).toBeInTheDocument()
    fireEvent.click(button('⏸ Pausar'))
    push(entry('pausado'))
    expect(screen.queryByText('pausado')).not.toBeInTheDocument()

    fireEvent.click(button('Limpar'))
    expect(bridge.clearServerLogs).toHaveBeenCalled()
    view.unmount()
    expect(unsub).toHaveBeenCalled()
  })

  it('copia os logs filtrados e volta ao rótulo original', async () => {
    vi.useFakeTimers()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText')
    render(<DebugPanel />)
    act(() => console.error('linha'))

    writeText.mockResolvedValueOnce(undefined)
    await act(async () => { fireEvent.click(button('Copiar')) })
    expect(writeText).toHaveBeenCalledWith(expect.stringMatching(/\[error\] \(renderer\) linha$/))
    expect(button('Copiado')).toBeInTheDocument()
    act(() => { vi.advanceTimersByTime(2000) })
    expect(button('Copiar')).toBeInTheDocument()

    writeText.mockRejectedValueOnce(new Error('NotAllowedError'))
    await act(async () => { fireEvent.click(button('Copiar')) })
    expect(button('Falhou')).toBeInTheDocument()
  })

  it('desliga o auto-scroll quando o usuário rola para cima', () => {
    const { container } = render(<DebugPanel />)
    const checkbox = screen.getByRole('checkbox', { name: 'auto-scroll' })
    const list = container.querySelector('.overflow-y-auto') as HTMLDivElement

    fireEvent.scroll(list)
    expect(checkbox).toBeChecked()

    Object.defineProperty(list, 'scrollHeight', { configurable: true, value: 500 })
    fireEvent.scroll(list)
    expect(checkbox).not.toBeChecked()
    fireEvent.scroll(list)

    fireEvent.click(checkbox)
    expect(checkbox).toBeChecked()
  })
})
