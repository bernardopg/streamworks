import { useState, useCallback, useRef } from 'react'
import {
  apiUpdate, apiFetch, apiMerge, apiNormalize,
  apiProfiles, apiArchive, apiDashboard,
  cancelJob, fetchValidateStatus,
  type PipelineJobResponse,
} from '@/api/client'

type StepId = 'update' | 'fetch' | 'merge' | 'normalize' | 'profiles' | 'archive' | 'dashboard'
type StepState = 'idle' | 'running' | 'ok' | 'error'

interface Step {
  id: StepId
  label: string
  hint: string
  fn: () => Promise<PipelineJobResponse>
  group: 'primary' | 'secondary'
}

const STEPS: Step[] = [
  { id: 'update',    label: 'Update',     hint: 'fetch → merge → normalize → profiles → dashboard', fn: apiUpdate,    group: 'primary' },
  { id: 'fetch',     label: 'Fetch',      hint: 'Baixa fontes diretas e descobertas',               fn: apiFetch,     group: 'secondary' },
  { id: 'merge',     label: 'Merge',      hint: 'Consolida raw em master.m3u',                      fn: apiMerge,     group: 'secondary' },
  { id: 'normalize', label: 'Normalize',  hint: 'Filtra, deduplica e enriquece',                    fn: apiNormalize, group: 'secondary' },
  { id: 'profiles',  label: 'Profiles',   hint: 'Gera playlists por perfil',                        fn: apiProfiles,  group: 'secondary' },
  { id: 'archive',   label: 'Archive',    hint: 'Copia saídas para histórico',                      fn: apiArchive,   group: 'secondary' },
  { id: 'dashboard', label: 'Dashboard',  hint: 'Regenera index.html e latest.json',                fn: apiDashboard, group: 'secondary' },
]

function StateIcon({ state }: { state: StepState }) {
  if (state === 'running') return (
    <span className="h-3 w-3 rounded-full border-2 border-violet-400 border-t-transparent animate-spin" aria-hidden />
  )
  if (state === 'ok') return <span className="text-emerald-400 text-xs font-black" aria-hidden>✓</span>
  if (state === 'error') return <span className="text-red-400 text-xs font-black" aria-hidden>✗</span>
  return null
}

interface Props {
  onJobComplete?: () => void
}

export default function PipelinePanel({ onJobComplete }: Props) {
  const [states, setStates] = useState<Record<StepId, StepState>>({
    update: 'idle', fetch: 'idle', merge: 'idle', normalize: 'idle',
    profiles: 'idle', archive: 'idle', dashboard: 'idle',
  })
  const [activeStep, setActiveStep] = useState<StepId | null>(null)
  const [log, setLog] = useState<string[]>([])
  const [showLog, setShowLog] = useState(false)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const logRef = useRef<HTMLDivElement>(null)

  const stopPoll = useCallback(() => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null }
  }, [])

  const appendLog = useCallback((line: string) => {
    setLog(prev => {
      const next = [...prev, line].slice(-200)
      return next
    })
    requestAnimationFrame(() => {
      if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight
    })
  }, [])

  const startPoll = useCallback((stepId: StepId) => {
    let lastLogLen = 0
    pollRef.current = setInterval(async () => {
      try {
        const vs = await fetchValidateStatus()
        if (vs.log.length > lastLogLen) {
          vs.log.slice(lastLogLen).forEach(l => appendLog(l))
          lastLogLen = vs.log.length
        }
        if (!vs.running) {
          stopPoll()
          const success = vs.exitcode === 0
          setStates(prev => ({ ...prev, [stepId]: success ? 'ok' : 'error' }))
          setActiveStep(null)
          if (success) onJobComplete?.()
        }
      } catch { /* server hiccup */ }
    }, 1200)
  }, [appendLog, stopPoll, onJobComplete])

  const runStep = useCallback(async (step: Step) => {
    if (activeStep) return
    setActiveStep(step.id)
    setStates(prev => ({ ...prev, [step.id]: 'running' }))
    setLog([])
    setShowLog(true)
    appendLog(`[info] iniciando ${step.id}…`)
    try {
      const res = await step.fn()
      if (!res.ok) {
        appendLog(`[error] ${res.message ?? 'falhou ao iniciar'}`)
        setStates(prev => ({ ...prev, [step.id]: 'error' }))
        setActiveStep(null)
        return
      }
      appendLog(`[info] job iniciado — aguardando conclusão…`)
      startPoll(step.id)
    } catch (err) {
      appendLog(`[error] ${err instanceof Error ? err.message : String(err)}`)
      setStates(prev => ({ ...prev, [step.id]: 'error' }))
      setActiveStep(null)
    }
  }, [activeStep, appendLog, startPoll])

  const handleCancel = useCallback(async () => {
    if (!activeStep) return
    appendLog('[info] cancelando…')
    await cancelJob().catch(() => {})
  }, [activeStep, appendLog])

  const primary = STEPS.filter(s => s.group === 'primary')
  const secondary = STEPS.filter(s => s.group === 'secondary')

  return (
    <div className="space-y-3">
      {/* Primary action */}
      {primary.map(step => (
        <button
          key={step.id}
          onClick={() => void runStep(step)}
          disabled={activeStep !== null}
          title={step.hint}
          className={`flex w-full items-center justify-between gap-2 rounded-xl border px-4 py-3 text-left text-sm font-bold transition ${
            states[step.id] === 'running'
              ? 'border-violet-400/30 bg-violet-400/10 text-violet-200 cursor-not-allowed'
              : states[step.id] === 'ok'
              ? 'border-emerald-400/20 bg-emerald-400/8 text-emerald-200 hover:bg-emerald-400/12'
              : states[step.id] === 'error'
              ? 'border-red-400/20 bg-red-400/8 text-red-300 hover:bg-red-400/12'
              : 'border-violet-400/20 bg-violet-400/8 text-violet-100 hover:bg-violet-400/15 disabled:cursor-not-allowed disabled:opacity-50'
          }`}
        >
          <span className="flex items-center gap-2">
            <StateIcon state={states[step.id]} />
            {step.label}
          </span>
          <span className="text-[10px] font-normal text-ink-600 hidden sm:inline">{step.hint}</span>
        </button>
      ))}

      {/* Secondary steps grid */}
      <div className="grid grid-cols-2 gap-1.5 xs:grid-cols-3 sm:grid-cols-6">
        {secondary.map(step => (
          <button
            key={step.id}
            onClick={() => void runStep(step)}
            disabled={activeStep !== null}
            title={step.hint}
            className={`flex min-h-12 flex-col items-center justify-center gap-1 rounded-lg border px-2 py-2 text-center text-[10px] font-bold uppercase tracking-wider transition ${
              states[step.id] === 'running'
                ? 'border-violet-400/30 bg-violet-400/10 text-violet-300 cursor-not-allowed'
                : states[step.id] === 'ok'
                ? 'border-emerald-400/20 bg-emerald-400/8 text-emerald-400'
                : states[step.id] === 'error'
                ? 'border-red-400/20 bg-red-400/8 text-red-400'
                : 'border-white/10 text-ink-600 hover:border-white/20 hover:text-ink-300 disabled:cursor-not-allowed disabled:opacity-40'
            }`}
          >
            <StateIcon state={states[step.id]} />
            {step.label}
          </button>
        ))}
      </div>

      {/* Controls */}
      {activeStep && (
        <div className="flex items-center gap-3">
          <span className="text-[10px] text-ink-500">
            {STEPS.find(s => s.id === activeStep)?.hint}
          </span>
          <button
            onClick={() => void handleCancel()}
            className="ml-auto text-[10px] text-red-400 underline hover:text-red-300"
          >
            cancelar
          </button>
        </div>
      )}

      {/* Log toggle */}
      {log.length > 0 && (
        <div>
          <button
            onClick={() => setShowLog(v => !v)}
            className="text-[10px] text-ink-600 underline hover:text-ink-400"
          >
            {showLog ? 'ocultar log' : 'ver log'}
          </button>
          {showLog && (
            <div
              ref={logRef}
              className="mt-1.5 max-h-36 overflow-y-auto rounded-xl border border-white/8 bg-black/30 p-2 font-mono text-[10px] text-ink-500"
              aria-live="polite"
            >
              {log.map((line, i) => (
                <div
                  key={i}
                  className={`truncate ${
                    line.includes('[error]') ? 'text-red-400'
                    : line.includes('[warn]') ? 'text-amber-400'
                    : line.includes('[info]') ? 'text-ink-400'
                    : ''
                  }`}
                >
                  {line}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
