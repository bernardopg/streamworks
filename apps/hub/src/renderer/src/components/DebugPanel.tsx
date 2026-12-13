import { Pause, Play } from 'lucide-react'
import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import type { LogEntry } from '@/types'

type LevelFilter = 'all' | 'info' | 'warn' | 'error'

const LEVEL_STYLE: Record<LogEntry['level'], string> = {
  info: 'text-ink-400',
  warn: 'text-amber-300',
  error: 'text-red-300',
}

const SOURCE_BADGE: Record<string, string> = {
  server: 'border-violet-400/20 bg-violet-400/10 text-violet-200',
  main: 'border-sky-400/20 bg-sky-400/10 text-sky-200',
  renderer: 'border-emerald-400/20 bg-emerald-400/10 text-emerald-200',
}

function fmtTime(ts: number): string {
  const d = new Date(ts)
  return d.toLocaleTimeString('pt-BR', { hour12: false }) + '.' + String(d.getMilliseconds()).padStart(3, '0')
}

export default function DebugPanel(): React.JSX.Element {
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [filter, setFilter] = useState<LevelFilter>('all')
  const [paused, setPaused] = useState(false)
  const [autoScroll, setAutoScroll] = useState(true)
  const [copyState, setCopyState] = useState<'idle' | 'ok' | 'fail'>('idle')
  const scrollRef = useRef<HTMLDivElement>(null)
  const pausedRef = useRef(paused)
  // Ref espelha o estado para os listeners globais; atualizar no efeito evita
  // escrever ref durante o render (react-hooks/refs).
  useEffect(() => {
    pausedRef.current = paused
  }, [paused])

  const hasBridge = Boolean(window.electron?.onServerLog)

  // Captura erros/warnings do próprio renderer (console + window.onerror) e mistura no stream.
  useEffect(() => {
    const local: LogEntry[] = []
    const add = (level: LogEntry['level'], text: string): void => {
      if (pausedRef.current) return
      const entry: LogEntry = { ts: Date.now(), level, source: 'renderer', text }
      local.push(entry)
      setLogs(prev => [...prev, entry].slice(-1000))
    }
    const origErr = console.error
    const origWarn = console.warn
    console.error = (...args: unknown[]) => { add('error', args.map(String).join(' ')); origErr(...args) }
    console.warn = (...args: unknown[]) => { add('warn', args.map(String).join(' ')); origWarn(...args) }
    const onErr = (e: ErrorEvent): void => add('error', `${e.message} @ ${e.filename}:${e.lineno}`)
    const onRej = (e: PromiseRejectionEvent): void => add('error', `Unhandled rejection: ${String(e.reason)}`)
    window.addEventListener('error', onErr)
    window.addEventListener('unhandledrejection', onRej)
    return () => {
      console.error = origErr
      console.warn = origWarn
      window.removeEventListener('error', onErr)
      window.removeEventListener('unhandledrejection', onRej)
    }
  }, [])

  // Snapshot inicial + assinatura ao stream live de logs do servidor (via IPC).
  useEffect(() => {
    if (!hasBridge) return
    void window.electron?.getServerLogs().then(snapshot => {
      setLogs(prev => {
        const merged = [...snapshot, ...prev]
        return merged.slice(-1000)
      })
    })
    const unsub = window.electron?.onServerLog((entry) => {
      if (pausedRef.current) return
      setLogs(prev => [...prev, entry].slice(-1000))
    })
    return () => { if (unsub) unsub() }
  }, [hasBridge])

  useEffect(() => {
    if (autoScroll && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [logs, autoScroll])

  const filtered = useMemo(
    () => filter === 'all' ? logs : logs.filter(l => l.level === filter),
    [logs, filter],
  )

  const counts = useMemo(() => ({
    all: logs.length,
    info: logs.filter(l => l.level === 'info').length,
    warn: logs.filter(l => l.level === 'warn').length,
    error: logs.filter(l => l.level === 'error').length,
  }), [logs])

  const clearAll = useCallback(() => {
    setLogs([])
    void window.electron?.clearServerLogs?.()
  }, [])

  const copyAll = useCallback(() => {
    const text = filtered.map(l => `${fmtTime(l.ts)} [${l.level}] (${l.source}) ${l.text}`).join('\n')
    // Sem catch, uma cópia negada virava "Uncaught (in promise) NotAllowedError"
    // na própria lista de logs que o botão tenta copiar.
    navigator.clipboard?.writeText(text).then(
      () => setCopyState('ok'),
      () => setCopyState('fail'),
    )
  }, [filtered])

  useEffect(() => {
    if (copyState === 'idle') return
    const timer = window.setTimeout(() => setCopyState('idle'), 2000)
    return () => window.clearTimeout(timer)
  }, [copyState])

  return (
    <section className="mx-[var(--page-pad)] my-5 flex h-[calc(100dvh-6.5rem)] min-h-0 flex-col space-y-4 desktop:my-7 desktop:h-[calc(100dvh-7.5rem)]">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-black tracking-tight text-ink-50">Debug · Logs</h1>
          <p className="text-sm text-ink-500">
            {hasBridge
              ? 'Stream de logs do servidor + erros do renderer em tempo real.'
              : 'Ponte IPC indisponível — exibindo apenas erros/warnings do renderer.'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button onClick={() => setPaused(p => !p)} className={`btn-ghost inline-flex items-center gap-1.5 text-xs ${paused ? 'text-amber-300' : ''}`}>
            {paused ? <Play size={12} fill="currentColor" aria-hidden="true" /> : <Pause size={12} fill="currentColor" aria-hidden="true" />}
            {paused ? 'Retomar' : 'Pausar'}
          </button>
          <button onClick={copyAll} className="btn-ghost text-xs">
            {copyState === 'ok' ? 'Copiado' : copyState === 'fail' ? 'Falhou' : 'Copiar'}
          </button>
          <button onClick={clearAll} className="btn-ghost text-xs text-red-300">Limpar</button>
        </div>
      </header>

      <div className="flex flex-wrap items-center gap-2">
        {(['all', 'info', 'warn', 'error'] as LevelFilter[]).map(lvl => (
          <button
            key={lvl}
            onClick={() => setFilter(lvl)}
            className={`rounded-full border px-3 py-1 text-[11px] font-bold uppercase tracking-wider transition touch:min-h-11 ${
              filter === lvl
                ? 'border-violet-400/40 bg-violet-400/15 text-violet-100'
                : 'border-white/10 bg-white/[0.03] text-ink-500 hover:bg-white/[0.06]'
            }`}
          >
            {lvl === 'all' ? 'Todos' : lvl} · {counts[lvl]}
          </button>
        ))}
        <label className="ml-auto flex min-h-9 items-center gap-1.5 rounded-lg px-1 text-[11px] text-ink-500">
          <input type="checkbox" checked={autoScroll} onChange={e => setAutoScroll(e.target.checked)} />
          auto-scroll
        </label>
      </div>

      <div
        ref={scrollRef}
        className="flex-1 overflow-y-auto rounded-2xl border border-white/10 bg-black/40 p-3 font-mono text-[11px] leading-relaxed shadow-card"
        onScroll={(e) => {
          const el = e.currentTarget
          const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40
          if (!atBottom && autoScroll) setAutoScroll(false)
        }}
      >
        {filtered.length === 0 ? (
          <div className="py-10 text-center text-ink-500">Sem logs {filter !== 'all' ? `de nível "${filter}"` : 'ainda'}.</div>
        ) : (
          filtered.map((l, i) => (
            <div key={l.ts + '-' + i} className="flex gap-2 py-0.5 hover:bg-white/[0.02]">
              <span className="shrink-0 text-ink-500">{fmtTime(l.ts)}</span>
              <span className={`shrink-0 rounded border px-1 text-[9px] uppercase ${SOURCE_BADGE[l.source] ?? SOURCE_BADGE.main}`}>
                {l.source}
              </span>
              <span className={`whitespace-pre-wrap wrap-anywhere ${LEVEL_STYLE[l.level]}`}>{l.text}</span>
            </div>
          ))
        )}
      </div>
    </section>
  )
}
