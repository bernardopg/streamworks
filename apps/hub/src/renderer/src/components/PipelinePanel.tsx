import { Ban, Check, X } from 'lucide-react'
import { useState, useCallback, useEffect, useRef } from 'react'
import {
  apiUpdate, apiFetch, apiMerge, apiNormalize,
  apiProfiles, apiArchive, apiDashboard, apiValidateVod,
  cancelJob, fetchValidateStatus,
  type PipelineJobResponse,
} from '@/api/client'

type StepId = 'update' | 'vod' | 'fetch' | 'merge' | 'normalize' | 'profiles' | 'archive' | 'dashboard'
type StepState = 'idle' | 'running' | 'ok' | 'error' | 'cancelled'

interface Step {
  id: StepId
  label: string
  hint: string
  fn: () => Promise<PipelineJobResponse>
  group: 'primary' | 'secondary'
}

const STEPS: Step[] = [
  { id: 'update',    label: 'Update',     hint: 'fetch → merge → normalize → profiles → dashboard', fn: apiUpdate,    group: 'primary' },
  { id: 'vod',       label: 'Filmes e séries', hint: 'Valida o VOD já coletado e monta o Cinema', fn: apiValidateVod, group: 'primary' },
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
  if (state === 'ok') return <Check size={13} className="text-emerald-400" aria-hidden />
  if (state === 'error') return <X size={13} className="text-red-400" aria-hidden />
  if (state === 'cancelled') return <Ban size={13} className="text-amber-400" aria-hidden />
  return null
}

interface Props {
  disabled?: boolean
  onJobComplete?: () => void
}

export default function PipelinePanel({ disabled = false, onJobComplete }: Props) {
  const [states, setStates] = useState<Record<StepId, StepState>>({
    update: 'idle', vod: 'idle', fetch: 'idle', merge: 'idle', normalize: 'idle',
    profiles: 'idle', archive: 'idle', dashboard: 'idle',
  })
  const [activeStep, setActiveStep] = useState<StepId | 'external' | null>(null)
  const [log, setLog] = useState<string[]>([])
  const [showLog, setShowLog] = useState(false)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const pollFailuresRef = useRef(0)
  const activeJobIdRef = useRef<string | null>(null)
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

  const startPoll = useCallback((
    stepId: StepId | null,
    initialLogLen = 0,
    expectedJobId?: string,
  ) => {
    let lastLogLen = initialLogLen
    activeJobIdRef.current = expectedJobId ?? null
    pollFailuresRef.current = 0
    pollRef.current = setInterval(async () => {
      try {
        const vs = await fetchValidateStatus()
        pollFailuresRef.current = 0
        if (expectedJobId && vs.job_id !== expectedJobId) {
          stopPoll()
          activeJobIdRef.current = null
          if (stepId) setStates(prev => ({ ...prev, [stepId]: 'error' }))
          setActiveStep(null)
          appendLog('[error] o backend iniciou outra operação antes deste status ser coletado')
          return
        }
        if (vs.log.length > lastLogLen) {
          vs.log.slice(lastLogLen).forEach(l => appendLog(l))
          lastLogLen = vs.log.length
        }
        if (!vs.running) {
          stopPoll()
          activeJobIdRef.current = null
          const success = vs.exitcode === 0
          if (stepId) setStates(prev => ({
            ...prev,
            [stepId]: success ? 'ok' : vs.cancelled ? 'cancelled' : 'error',
          }))
          setActiveStep(null)
          if (success) onJobComplete?.()
        }
      } catch (err) {
        pollFailuresRef.current += 1
        if (pollFailuresRef.current < 3) return
        stopPoll()
        activeJobIdRef.current = null
        if (stepId) setStates(prev => ({ ...prev, [stepId]: 'error' }))
        setActiveStep(null)
        appendLog(`[error] falha ao acompanhar o backend: ${err instanceof Error ? err.message : String(err)}`)
      }
    }, 1200)
  }, [appendLog, stopPoll, onJobComplete])

  useEffect(() => {
    let cancelled = false
    fetchValidateStatus()
      .then(status => {
        if (cancelled || !status.running) return
        const step = STEPS.find(candidate => candidate.id === status.preset)
        setLog(status.log)
        setShowLog(true)
        if (step) {
          setActiveStep(step.id)
          setStates(prev => ({ ...prev, [step.id]: 'running' }))
          startPoll(step.id, status.log.length, status.job_id)
        } else {
          setActiveStep('external')
          appendLog(`[info] operação ${status.preset ?? 'externa'} em andamento`)
          startPoll(null, status.log.length, status.job_id)
        }
      })
      .catch(() => {})
    return () => {
      cancelled = true
      stopPoll()
    }
  }, [appendLog, startPoll, stopPoll])

  const runStep = useCallback(async (step: Step) => {
    if (disabled || activeStep) return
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
      startPoll(step.id, 0, res.job_id)
    } catch (err) {
      appendLog(`[error] ${err instanceof Error ? err.message : String(err)}`)
      setStates(prev => ({ ...prev, [step.id]: 'error' }))
      setActiveStep(null)
    }
  }, [activeStep, appendLog, disabled, startPoll])

  const handleCancel = useCallback(async () => {
    if (disabled || !activeStep) return
    const jobId = activeJobIdRef.current
    if (!jobId) {
      appendLog('[error] identificador da operação indisponível; atualize o status')
      return
    }
    appendLog('[info] cancelando…')
    try {
      const response = await cancelJob(jobId)
      if (!response.ok) appendLog(`[error] ${response.message ?? 'não foi possível cancelar'}`)
    } catch (err) {
      appendLog(`[error] ${err instanceof Error ? err.message : String(err)}`)
    }
  }, [activeStep, appendLog, disabled])

  const primary = STEPS.filter(s => s.group === 'primary')
  const secondary = STEPS.filter(s => s.group === 'secondary')

  return (
    <div className="space-y-3">
      {/* Primary action */}
      {primary.map(step => (
        <button
          key={step.id}
          onClick={() => void runStep(step)}
          disabled={disabled || activeStep !== null}
          title={step.hint}
          className={`flex w-full items-center justify-between gap-2 rounded-xl border px-4 py-3 text-left text-sm font-bold transition ${
            states[step.id] === 'running'
              ? 'border-violet-400/30 bg-violet-400/10 text-violet-200 cursor-not-allowed'
              : states[step.id] === 'ok'
              ? 'border-emerald-400/20 bg-emerald-400/8 text-emerald-200 hover:bg-emerald-400/12'
              : states[step.id] === 'error'
              ? 'border-red-400/20 bg-red-400/8 text-red-300 hover:bg-red-400/12'
              : states[step.id] === 'cancelled'
              ? 'border-amber-400/20 bg-amber-400/8 text-amber-300 hover:bg-amber-400/12'
              : 'border-violet-400/20 bg-violet-400/8 text-violet-100 hover:bg-violet-400/15 disabled:cursor-not-allowed disabled:opacity-50'
          }`}
        >
          <span className="flex items-center gap-2">
            <StateIcon state={states[step.id]} />
            {step.label}
          </span>
          <span className="text-[10px] font-normal text-ink-500 hidden sm:inline">{step.hint}</span>
        </button>
      ))}

      {/* Secondary steps grid */}
      <div className="grid grid-cols-2 gap-1.5 xs:grid-cols-3 sm:grid-cols-6">
        {secondary.map(step => (
          <button
            key={step.id}
            onClick={() => void runStep(step)}
            disabled={disabled || activeStep !== null}
            title={step.hint}
            className={`flex min-h-12 flex-col items-center justify-center gap-1 rounded-lg border px-2 py-2 text-center text-[10px] font-bold uppercase tracking-wider transition ${
              states[step.id] === 'running'
                ? 'border-violet-400/30 bg-violet-400/10 text-violet-300 cursor-not-allowed'
                : states[step.id] === 'ok'
                ? 'border-emerald-400/20 bg-emerald-400/8 text-emerald-400'
                : states[step.id] === 'error'
                ? 'border-red-400/20 bg-red-400/8 text-red-400'
                : states[step.id] === 'cancelled'
                ? 'border-amber-400/20 bg-amber-400/8 text-amber-400'
                : 'border-white/10 text-ink-500 hover:border-white/20 hover:text-ink-300 disabled:cursor-not-allowed disabled:opacity-40'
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
            {activeStep === 'external'
              ? 'Outra operação do backend está em andamento'
              : STEPS.find(s => s.id === activeStep)?.hint}
          </span>
          <button
            onClick={() => void handleCancel()}
            disabled={disabled}
            className="ml-auto text-[10px] text-red-400 underline hover:text-red-300 disabled:cursor-not-allowed disabled:opacity-40"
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
            className="text-[10px] text-ink-500 underline hover:text-ink-400"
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
                  className={`${
                    line.includes('[error]') ? 'break-words text-red-400'
                    : line.includes('[warn]') ? 'truncate text-amber-400'
                    : line.includes('[info]') ? 'truncate text-ink-400'
                    : 'truncate'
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
